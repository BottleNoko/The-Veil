"""Deterministic checks for model output only. Never rewrite the source text."""
from collections import Counter,defaultdict
import re
import unicodedata

from trpg_server.agents.narrative.model import TREE_KINDS, EDGE_TYPES, normalize_visibility
from trpg_server.scenario_bundle import _EDGE_ALIASES

_CODE = re.compile(r"^\s*(?:#+\s*)?([A-Z]{1,3})(\d{1,3})\s*[：:．.、\-]\s*(\S+)",re.I)
_DICE = re.compile(r"(?<![\da-z])(\d{1,3}d\d{1,4}(?:[+-]\d+)?)(?![\da-z])",re.I)
_AVG = re.compile(r"(?<!\d)(\d{1,3})\((\d{1,3}d(\d{1,4})(?:[+-]\d+)?)\)",re.I)
_DC = re.compile(r"(?<![a-z])dc(\d+)(?!\d)",re.I)
_SECRET = re.compile(r"幕后|真相|主持人|守秘人|守密人|玩家不知道|冒险背景|关键情节|结局|奖励|伏击|隐藏|如果|检定|豁免|伤害|[0-9]\s*XP|DC\s*\d",re.I)
_PLAYERS = re.compile(r"向玩家朗读|读给玩家|公开朗读|玩家可见|盒装文本|read aloud",re.I)
_PATH = re.compile(
    r"(?:通往|直通|通向|连接至)\s*(?:[^。；，,\n（）()]{1,28}[（(]\s*)?"
    r"(?:区域\s*)?([A-Za-z]{1,3}\d{1,3})(?![A-Za-z0-9])"
)
_MOVE = {"adjacent","portal","leads_to","next"}


def folded(text):
    return re.sub(r"\s+","",unicodedata.normalize("NFKC",text)).lower()


def numbered(lines):
    return [m for line in lines if (m:=_CODE.match(line))]


def correct_rooms(modules):
    # A heading, a matching body anchor and other scenes in the same series
    # distinguish room numbers from equipment serials and isolated table rows.
    anchors = []
    for m in modules:
        a,b = _CODE.match(m["title"]),_CODE.match(m["content"])
        if a and b and a.groups()[:2]==b.groups()[:2]:
            anchors.append((a,m))
    groups = Counter(a[1] for a,m in anchors if m["module_type"]=="scene")
    for a,m in anchors:
        if groups[a[1]] >= 2 and m["module_type"] in {"item","clue","background","custom"} and re.search(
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
    by_code=defaultdict(list)
    for m in modules:
        code=_CODE.match(m["title"])
        if code and m["module_type"]=="scene":
            by_code[code[1].upper()+code[2]].append(m)
    candidates = {}
    # Require an explicit source phrase, not merely two codes in a paragraph.
    for seq in by_code.values():
        if len(seq)!=1:
            continue
        m=seq[0]
        for match in _PATH.finditer(m["content"]):
            dest=by_code.get(match[1].upper(),[])
            if len(dest)==1 and dest[0]["id"]!=m["id"]:
                candidates[m["id"],dest[0]["id"]] = match[0]
    seen={}
    kept=[]
    for edge in graph.get("edges") or []:
        src=edge.get("from") or edge.get("from_id")
        dst=edge.get("to") or edge.get("to_id")
        typ=str(edge.get("type") or "").lower().strip()
        typ = _EDGE_ALIASES.get(typ, typ)
        edge["type"] = typ
        if typ in _MOVE:
            origin=lookup(src)
            if origin and _CODE.match(origin["title"]):
                evidence=edge.get("evidence")
                quote=str(evidence.get("quote","")) if isinstance(evidence,dict) else ""
                target = lookup(dst)
                anchor = _CODE.match(target["title"]) if target else None
                target_code = (anchor[1].upper() + anchor[2]) if anchor else ""
                if (not quote or quote not in origin["content"] or not target_code
                        or target_code not in [m[1].upper() for m in _PATH.finditer(quote)]):
                    origin.setdefault("_check",[]).append("通道缺少原文依据，未自动连接")
                    continue
                # A numbered exit can still be locked or secret. Leave it for the host.
                edge["visibility"]="kp_only"
                candidates.pop((src,dst),None)
            if "按章节顺序推定" in str(edge.get("label","")):
                continue
        else:
            edge["visibility"]="kp_only"
            if typ and typ not in EDGE_TYPES and typ not in _EDGE_ALIASES:
                edge["type"]="relationship" if kinds.get(src)==kinds.get(dst)=="npc" else "mentions"
                edge["label"]=str(edge.get("label") or typ)
                edge["hard"]=False
                edge.pop("condition",None)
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
    # Preserve authored traversal between neutral markers. Never expose room text or NPCs.
    routes={graph.get("start")}
    for edge in kept:
        if edge.get("type") in _MOVE and normalize_visibility(edge.get("visibility"))=="public":
            routes.update((edge.get("from"),edge.get("to")))
    for node in graph["nodes"]:
        if node.get("kind") in TREE_KINDS and node["id"] in routes:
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

