"""Deterministic checks for model output only. Never rewrite the source text."""
from collections import Counter,defaultdict
import re
import unicodedata

from trpg_server.agents.narrative.model import TREE_KINDS, EDGE_TYPES, normalize_visibility
from trpg_server.scenario_bundle import _EDGE_ALIASES

_CODE = re.compile(r"^\s*#*\s*[(【\[]?([A-Z]{1,3})([0-9]{1,3})\s*[):.、\-】\]]\s*(\S+)", re.I)
_ENDING = re.compile(r"^(?:结局|结尾|ending)(?:[甲乙丙丁一二三四五六七八九十\dA-Za-z]{1,3})?(?:$|[:、.·—-].+)", re.I)
_DICE = re.compile(r"(?<![\da-z])(\d{1,3}d\d{1,4}(?:[+-]\d+)?)(?![\da-z])",re.I)
_AVG = re.compile(r"(?<!\d)(\d{1,3})\((\d{1,3}d(\d{1,4})(?:[+-]\d+)?)\)",re.I)
_DC = re.compile(r"(?<![a-z])dc(\d+)(?!\d)",re.I)
_SECRET = re.compile(r"幕后|真相|主持人|守秘人|守密人|玩家不知道|冒险背景|关键情节|结局|奖励|伏击|隐藏|如果|检定|豁免|伤害|[0-9]\s*XP|DC\s*\d",re.I)
_PLAYERS = re.compile(r"向玩家朗读|读给玩家|公开朗读|玩家可见|盒装文本|read aloud",re.I)
_PATH = re.compile(r"通往|直通|通向|连接至|通到|(?:进入|转至|达成|触发)(?=结局)|\b(?:leads?|connects?)\s+to\s+", re.I)
_REFERENCE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{1,3}\d{1,3})(?![A-Za-z0-9])")
_DEST = re.compile(r"(?:[^,;()。]{1,28}\()?[(【\[]?(?:区域|地点|房间)?([A-Z]{1,3}\d{1,3})(?![A-Za-z0-9])", re.I)
# Check the complete source sentence. A short model quotation can omit a negation or a lock.
_LIMIT = re.compile(
    r"不|未|无|否|非|难以|别|请勿|禁止|并没|封|锁|堵|阻|坍|塌|断|毁|死路|关闭|上闩|暗门|秘密|隐藏|以为|似乎|声称|据说|"
    r"若|如果|只有|仅在|除非|当.{1,80}时|之后|才能|才会|需要|必须|钥匙|条件|成功|失败|检定|判定|豁免|[?？]|"
    r"\b(?:not|never|if|unless|locked|closed|secret|blocked|sealed|requires?|only)\b", re.I)
_MOVE = {"adjacent","portal","leads_to","next"}
_BARRIER = re.compile(r"封死|封锁|锁住|上锁|堵住|坍塌|断路|不可达|禁止|(?:不能|无法|不得|才能|方可)(?:进|前往|离开|到达)|\b(?:locked|blocked|sealed)\b", re.I)


def folded(text):
    return re.sub(r"\s+","",unicodedata.normalize("NFKC",text)).lower()


def numbered(lines):
    return [m for line in lines if (m:=_heading(line))]


def _heading(text):
    return _CODE.match(unicodedata.normalize("NFKC", text[:180]))


def correct_rooms(modules):
    # A heading, a matching body anchor and other scenes in the same series
    # distinguish room numbers from equipment serials and isolated table rows.
    anchors = []
    for m in modules:
        a,b = _heading(m["title"]),_heading(m["content"])
        title = folded(m["title"]).lstrip("#*").rstrip("*")
        first = folded(m["content"].partition("\n")[0]).lstrip("#*").rstrip("*")
        if m["module_type"] in {"scene","background","custom","clue"} and title == first and _ENDING.fullmatch(title):
            m.update(module_type="ending", visibility="kp_only")
            m.setdefault("_fixed",[]).append("按原文独立标题恢复为结局")
        if a and b and a.groups()[:2]==b.groups()[:2]:
            anchors.append((a,m))
    groups = Counter(a[1].upper() for a,m in anchors if m["module_type"]=="scene")
    for a,m in anchors:
        if groups[a[1].upper()] >= 2 and m["module_type"] in {"item","clue","background","custom"} and re.search(
            r"室|厅|洞|巢|库|屋|门|房|处|隧道|入口|通道|走廊|大厅|坑|地窖|tower|hall|room|chamber|vault",a[3],re.I
        ):
            m["module_type"]="scene"
            m.setdefault("_fixed",[]).append("按原文编号和同组场景恢复为地点")


def verify_summary(item, module):
    summary = item.get("summary")
    if not isinstance(summary,str) or not summary:
        return
    source = folded(module["content"]) if module else ""
    value = folded(summary)
    missing = set(_DICE.findall(value))-set(_DICE.findall(source))
    dc = set(_DC.findall(value))-set(_DC.findall(source))
    if not missing and not dc:
        return
    # Only fix the unambiguous average/die mix-up. Otherwise keep the source as authority.
    found = defaultdict(set)
    for avg,dice,faces in _AVG.findall(source):
        found[avg+"d"+faces].add(avg+"（"+dice+"）")
    for expr in sorted(missing):
        options=found.get(expr,set())
        if len(options)!=1:
            continue
        replacement=next(iter(options))
        updated=_DICE.sub(lambda m: replacement if m[1].lower()==expr else m[0],summary)
        if updated!=summary:
            summary=updated
            module.setdefault("_fixed",[]).append(f"已按原文将 {expr} 改为 {replacement}")
    unknown=set(_DICE.findall(folded(summary)))-set(_DICE.findall(source))
    if unknown or dc:
        summary="具体检定和伤害请查阅原文。"
        reason="未采用缺少原文依据的摘要数值 " + "、".join(sorted(unknown)+["DC"+d for d in sorted(dc)])
        if module:
            module.setdefault("_check",[]).append(reason)
        else:
            item["_check"]=reason
    item["summary"]=summary


def _source_routes(modules):
    """Only unique, explicit and unconditional exits become private suggestions."""
    destinations = defaultdict(set)
    origins = []
    for m in modules:
        if m["module_type"] not in {"scene","ending"}:
            continue
        name = folded(m["title"]).lstrip("#*").rstrip("*")
        destinations[name].add(m["id"])
        if h := _heading(m["title"]):
            name = folded(h[1] + h[2])
            destinations[name].add(m["id"])
        if m["module_type"] == "scene":
            origins.append((m, name))
    candidates, withheld = {}, set()
    for module, name in origins:
        src = module["id"]
        mentioned = {src}
        for number, line in enumerate(module["content"].splitlines()):
            for segment in re.findall(r"[^。；;！？!?]+[。；;！？!?]?", line):
                sentence = unicodedata.normalize("NFKC", segment)
                for ref in _REFERENCE.findall(sentence):
                    targets = destinations.get(folded(ref), set())
                    if len(targets)==1 and not targets & mentioned:
                        module.setdefault("_references",[]).append((number,next(iter(targets))))
                        mentioned.update(targets)
                for match in _PATH.finditer(sentence):
                    tail = folded(sentence[match.end():match.end()+140]).lstrip("《「『【\"“")
                    code = _DEST.match(tail)
                    dest = code[1] if code else re.split(r"[，,。；;!?、）》」』】\"”]",tail,1)[0].rstrip(".")
                    options = destinations.get(dest, set())
                    if not dest or options == {src}:
                        continue
                    invalid = len(options)!=1 or len(destinations[name])!=1
                    if invalid or len(sentence)>320 or _LIMIT.search(sentence):
                        withheld.update((src, target) for target in options)
                        why = "目标缺失或同名" if invalid else "含限制或疑义"
                        module.setdefault("_questions",[]).append((number, "通道"+why+"，请核对 · "+segment.strip()[:72]))
                        continue
                    candidates[src,next(iter(options))] = segment.strip()
    return {pair:q for pair,q in candidates.items() if pair not in withheld}


def check_graph(modules,graph):
    """Bind evidence before the bundle normalizer replaces module IDs."""
    titles=defaultdict(list)
    indexed={}
    for m in modules:
        indexed[m["id"]]=m
        titles[m["title"]].append(m)
        verify_summary(m,m)
        if m.get("visibility")=="public":
            allowed = m["module_type"] in {"opening","handout"} and _PLAYERS.search(m["content"]) and not _SECRET.search(m["content"])
            if not allowed:
                m["visibility"]="kp_only"
                m.setdefault("_fixed",[]).append("未明确供玩家朗读，已设为仅主持人可见")
    def lookup(value):
        value=str(value or "")
        return indexed.get(value) or (titles[value][0] if len(titles[value])==1 else None)
    kinds={}
    for node in graph.get("nodes") or []:
        kind=node.get("kind")
        kinds[node["id"]]=kind
        if kind in TREE_KINDS:
            m=lookup(node["id"]) or lookup(node.get("title"))
            if m:
                node["summary"]=m.get("summary","")
                node["body_ref"]={"module_id":m["id"]}
            # Location text is kept for the host. Only explicitly public text is shared.
            node["visibility"]=m["visibility"] if m else "kp_only"
        else:
            m=lookup(node.get("location")) or lookup(node.get("parent"))
            verify_summary(node,m)
            node["visibility"]="kp_only"
    candidates = _source_routes(modules)
    names = {n["id"]:n.get("title") or "" for n in graph["nodes"]}
    locations = {n["id"]:lookup(n.get("location")) or lookup(n.get("parent")) for n in graph["nodes"]}
    seen={}
    kept=[]
    for edge in graph.get("edges") or []:
        src=edge.get("from") or edge.get("from_id")
        dst=edge.get("to") or edge.get("to_id")
        typ=str(edge.get("type") or "").lower().strip().replace(" ","_").replace("-","_")
        typ = _EDGE_ALIASES.get(typ, typ)
        edge["type"] = typ
        if typ in _MOVE:
            origin, target = lookup(src), lookup(dst)
            pair = (origin and origin["id"], target and target["id"])
            reject = edge.get("condition") or "按章节顺序推定" in str(edge.get("label",""))
            if reject:
                candidates.pop(pair,None)
            # Keep the existing linear story controls for unnumbered scenes without travel prose.
            # Require review before publishing and strip marker content in protect_narrative.
            if (not reject and origin and target and origin is not target and graph.get("topology")=="linear"
                    and origin["module_type"]=="scene" and target["module_type"] in {"scene","ending"}
                    and not _heading(origin["title"]) and not _heading(target["title"])
                    and not _PATH.search(origin["content"]) and not _BARRIER.search(origin["content"])
                    and not _LIMIT.search(str(edge.get("label","")))
                    and len(titles[origin["title"]]) == len(titles[target["title"]]) == 1):
                origin.setdefault("_check",[]).append(f"请核对剧情顺序 · {origin['title']} → {target['title']}，原文未写明通道")
                edge.pop("evidence",None)
                kept.append(edge)
                continue
            if origin and pair not in candidates:
                name = (target or {}).get("title") or dst
                origin.setdefault("_check",[]).append(f"通往{name}的通道缺少无条件的原文依据，未自动连接")
            # Generate one private, directed link from the full source fragment below.
            continue
        edge["visibility"]="kp_only"
        if typ and typ not in EDGE_TYPES and typ not in _EDGE_ALIASES:
            edge["type"]="relationship" if kinds.get(src)==kinds.get(dst)=="npc" else "mentions"
            edge["label"]=str(edge.get("label") or typ)
            edge["hard"]=False
            edge.pop("condition",None)
        if edge.get("type")=="relationship":
            edge["hard"]=False
            origin = locations.get(src) or locations.get(dst)
            evidence = edge.get("evidence")
            quote = str(evidence.get("quote") or "") if isinstance(evidence,dict) else ""
            if not origin or not quote or quote not in origin["content"] or not all(
                    names.get(k) and names[k] in quote for k in (src,dst)):
                edge.pop("evidence",None)
        if edge.get("type") in ("relationship","mentions"):
            key=(src,dst,edge["type"])
            if key in seen:
                prior=seen[key]
                prior["label"]=" / ".join(dict.fromkeys(filter(None,[str(prior.get("label") or ""),str(edge.get("label") or "")])))
                continue
            seen[key]=edge
        kept.append(edge)
    for (src,dst),quote in candidates.items():
        kept.append({"from":src,"to":dst,"type":"leads_to","hard":False,
                     "visibility":"kp_only","source":"source_text","evidence":{"quote":quote}})
    graph["edges"]=kept
    markers = {graph.get("start")}
    for edge in kept:
        if edge.get("type") in _MOVE and normalize_visibility(edge.get("visibility"))=="public":
            markers.update((edge.get("from"),edge.get("to")))
    for node in graph["nodes"]:
        if node.get("kind") in TREE_KINDS and node["id"] in markers:
            node["visibility"]="public"


def protect_narrative(data):
    """Never publish a model-generated scene synopsis or fabricated exits."""
    narrative=data["narrative"]
    narrative["meta"]["source_routes_only"]=True
    start=narrative["start"]
    locations={m.get("scene_id"):m for m in data["scenario"]["modules"] if m.get("scene_id")}
    for i,node in enumerate(narrative["nodes"],1):
        if node["kind"] not in TREE_KINDS:
            node["visibility"]="kp_only"
            continue
        m=locations.get(node["id"])
        if m:
            node["body_ref"]={"module_id":m["id"]}
        if node["id"]==start.get("location_id") or normalize_visibility(node.get("visibility"))=="public":
            # A public marker can remain usable without exposing a private description.
            node.update(title=f"场景 {i}",summary="",body="",keywords=[],aliases=[],visibility="public")
            for field in ("on_enter","on_reenter","objects","beats"):
                node.pop(field,None)
    for edge in narrative["edges"]:
        if edge["type"] not in _MOVE:
            edge["visibility"]="kp_only"
        elif edge.get("visibility")=="public":
            edge.update(label="",evidence={})

