"""Private import evidence. Never attach this record to a published scenario."""
import re
import unicodedata


def check_card(card, content):
    aliases = dict(str="力量", dex="敏捷", con="体质", app="外貌", pow="意志",
                   siz="体型", edu="教育", int="智力|灵感", luc="幸运",
                   hp="生命值?|耐久|体力", max_hp="最大生命值", armor="护甲",
                   mov="移动力?", build="体格")
    text = re.sub(r"[ \t]", "", unicodedata.normalize("NFKC", content)).lower()
    rejected = []

    def supported(label, value):
        name = label.lower()
        pattern = re.escape(name)
        if name in aliases:
            pattern += "|" + aliases[name]
        if re.search(r"(?<![a-z])(?:" + pattern + r")[:=]?" + re.escape(str(value).lower()) + r"(?![\d.])", text):
            return True
        rejected.append(f"{label} {value}")
        return False

    for group in ("attributes", "battle"):
        card[group] = {k:v for k,v in card[group].items() if supported(k,v)}
    card["skills"] = [s for s in card["skills"] if supported(s["name"], s["base"])]
    verified = []
    for weapon in card["weapons"]:
        name, damage = weapon["name"].lower(), weapon["damage"].lower()
        if damage and re.search(re.escape(name) + r"[^\n，,；;]{0,16}?(?<!\d)" + re.escape(damage) + r"(?![\d+\-])", text):
            verified.append(weapon)
        else:
            rejected.append(f"{name} {damage or '缺少伤害'}")
    card["weapons"] = verified
    return rejected


def save_audit(store, job_id, parsed, bundle=None):
    lines = parsed.markdown.split("\n")
    spans = parsed.line_pages or []
    pages = parsed.page_audit or []
    issues, sections, fixes, dropped, used = [], [], [], set(), set()

    def row(title, a=0, b=0, page=0):
        return dict(title=title, start=a, end=b, page=page or (spans[a-1][0] if 0<a<=len(spans) else 0),
                    last=spans[b-1][1] if 0<b<=len(spans) else page)

    for p in pages:
        if p["state"] not in ("原文", "OCR"):
            issues.append(row(p["state"], page=p["page"]))
    anchors = {}
    references = []
    if bundle:
        for item in bundle.get("exclusions") or []:
            a,b = sorted((int(item["line_start"]), int(item["line_end"])))
            a,b = max(a,1), min(b,len(lines))
            if a<=b:
                dropped.update(range(a,b+1))
                issues.append(row("已排除 · " + str(item.get("reason") or "请核对"), a,b))
        index = [0] + [i for i in range(1,len(lines)+1) if i not in dropped]
        for m in bundle.get("modules", []):
            a,b = m.get("start_line"),m.get("end_line")
            if not a or not b or not 0<a<=b<len(index):
                continue
            first, a, b = a, index[a], index[b]
            used.update(range(a,b+1))
            label = m["title"]
            location = row(label, a, b)
            if m.get("module_type")=="ending":
                location["category"]="结局"
            sections.append(location)
            if m.get("id"):
                anchors[m["id"]] = location
            if m.get("visibility") == "public":
                issues.append(row("核对玩家可见范围 · "+label,a,b))
            for reason in dict.fromkeys(m.pop("_fixed", [])):
                fixes.append(row(label+" · "+reason,a,b))
            for reason in dict.fromkeys(m.pop("_check", [])):
                issues.append(row(label+" · "+reason,a,b))
            for offset,reason in m.pop("_questions", []):
                line = index[first+offset] if 0 <= offset < len(index)-first else a
                issues.append(dict(row(label+" · "+reason,line,line), category="通道"))
            for offset,target in m.pop("_references", []):
                if 0<=offset<len(index)-first and len(references)<1000:
                    line=index[first+offset]
                    references.append(dict(row(label,line,line),src=m["id"],dst=target))
        gap = None
        for i in range(1,len(lines)+2):
            if i<=len(lines) and i not in used and i not in dropped and lines[i-1].strip():
                gap = gap or i
            elif gap:
                issues.append(row("未编入剧本，仍保留在原文",gap,i-1))
                gap = None
        graph = bundle.get("narrative") or {}
        for ref in references:
            target = anchors.get(ref["dst"])
            if target:
                ref["title"] += " 提到 " + target["title"] + " · 仅作索引"
        nodes = {n["id"]:n.get("title") or n["id"] for n in graph.get("nodes") or []}
        for node in graph.get("nodes") or []:
            ref = node.get("location") or node.get("parent")
            parent = anchors.get(ref) if isinstance(ref,str) else None
            if parent and node.get("id"):
                anchors[node["id"]] = parent
            if reason:=node.pop("_check",None):
                issues.append(dict(parent or row(""), title=str(node.get("title",""))+" · "+str(reason)))
        for edge in graph.get("edges") or []:
            a,b = edge.get("from"),edge.get("to")
            label = str(edge.get("label") or edge.get("type") or "")
            link = row(f"{nodes.get(a,a)} → {nodes.get(b,b)} · {label}")
            if a in anchors:
                link = dict(anchors[a], title=link["title"])
            evidence = edge.get("evidence")
            quote = str(evidence.get("quote") or "").strip() if isinstance(evidence,dict) else ""
            if quote and link["start"]:
                for i in range(link["start"],link["end"]+1):
                    if i not in dropped and quote in lines[i-1]:
                        link = row(link["title"],i,i)
                        break
            if edge.get("type") == "relationship":
                link["category"]="人物关系"
            elif edge.get("type") in {"leads_to","next","adjacent","portal"}:
                link["category"]="通道"
            if edge.get("type") == "relationship" and not quote:
                link["title"] += " · 人物关系待核实"
                issues.append(link)
            elif a not in nodes or b not in nodes or "推定" in label:
                issues.append(link)
            else:
                sections.append(link)
    figures = parsed.image_refs or []
    summary = dict(pages=len(pages), issues=len(issues), fixes=len(fixes), images=len(figures))
    store.save_intermediate(job_id, "source_audit", dict(pages=pages, issues=issues, sections=sections,
                            images=figures, spans=spans, fixes=fixes, anchors=anchors, references=references))
    store.update(job_id, source_summary=summary)



def restrict_exits(narrative):
    from trpg_server.agents.narrative.visibility import normalize_visibility
    private = {n.id for n in narrative.nodes if normalize_visibility(n.visibility) == "kp_only"}
    for edge in narrative.edges:
        if edge.from_id in private or edge.to_id in private:
            edge.visibility = "kp_only"


def review_graph(store, job_id, narrative):
    from trpg_server.agents.narrative.validate import validate_bundle
    restrict_exits(narrative)
    report = validate_bundle(narrative)
    audit = store.load_intermediate(job_id, "source_audit", {})
    if audit and report.issues:
        anchors = audit.get("anchors", {})
        locations = {}
        for node in narrative.nodes:
            ref = node.body_ref.get("module_id") or node.id
            locations[node.id] = anchors.get(ref) or dict(title=node.title, page=0, last=0, start=0, end=0)
        route_codes = {"location.unreachable", "location.isolated"}
        routes = {item.node_id:locations[item.node_id] for item in report.issues
                  if item.code in route_codes and item.node_id in locations}
        if routes:
            audit["routes"] = list(routes.values())
            hint = f"{len(routes)} 处地点的通道待确认。请在「待确认通道」中逐项对照原文。"
            audit["issues"].append(dict(audit["routes"][0], title=hint))
        for item in report.issues:
            if item.code in route_codes and item.node_id in routes:
                continue
            source = locations.get(item.node_id, dict(title="剧情关系", page=0, last=0, start=0, end=0))
            category = "结局" if "ending" in item.code else source.get("category","")
            audit["issues"].append(dict(source, title=f"{source['title']} · {item.message}",category=category))
        store.save_intermediate(job_id, "source_audit", audit)
        store.update(job_id, source_summary=dict(pages=len(audit["pages"]), images=len(audit["images"]), fixes=len(audit.get("fixes",[])),
                                                 issues=len(audit["issues"])))
    return report
