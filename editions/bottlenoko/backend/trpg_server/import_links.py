"""Owner-only edits to a finished AI draft. Never update an existing room or the source job."""
import hashlib
import json

from trpg_server.agents.narrative.model import NarrativeBundle, NarrativeEdge
from trpg_server.agents.narrative.validate import validate_bundle

MOVES = {"leads_to", "next", "portal", "adjacent"}


def _load(store, job):
    if job.get("status") != "done" or not job.get("source_summary") or job.get("metadata",{}).get("mode") != "ai":
        return None, ""
    raw = store.load_intermediate(job["id"], "narrative", {}) or {}
    if raw.get("meta",{}).get("generator") != "ai_import":
        return None, ""
    revision = hashlib.sha256(json.dumps(raw,sort_keys=True).encode()).hexdigest()
    return NarrativeBundle.from_dict(raw), revision


def _places(narrative):
    return {n.id:n for n in narrative.nodes if n.kind in {"area","location","ending"}}


def review_options(store, job, anchors):
    narrative, revision = _load(store, job)
    if not narrative:
        return
    places = _places(narrative)
    if len(places)<2:
        return
    nodes = []
    for key, n in places.items():
        ref = anchors.get(n.body_ref.get("module_id") or key) or {}
        nodes.append(dict(id=key, title=ref.get("title") or n.title, page=ref.get("page"),
                          start=ref.get("start"), end=ref.get("end"), module=n.body_ref.get("module_id") or key,
                          ending=n.kind=="ending"))
    links = [[i,e.from_id,e.to_id,e.bidirectional,e.visibility=="public"]
             for i,e in enumerate(narrative.edges) if e.type in MOVES and e.from_id in places and e.to_id in places]
    return dict(revision=revision, nodes=nodes, links=links)


def apply_choices(store, job, edits):
    """Accept only known ids and direction. Clients cannot choose visibility or attach data."""
    n, version = _load(store, job)
    if not n or not isinstance(edits,dict) or edits.get("revision")!=version:
        raise ValueError("预览已更新，请重新打开核对")
    places = _places(n)
    added, removed = edits.get("add"), edits.get("remove")
    if not (isinstance(added,list) and isinstance(removed,list) and len(added)<=500 and len(removed)<=len(n.edges)):
        raise ValueError("通道修改超出范围")
    for i in removed:
        if type(i) is not int or not 0<=i<len(n.edges):
            raise ValueError("通道编号无效")
        e=n.edges[i]
        if e.type not in MOVES or e.from_id not in places or e.to_id not in places:
            raise ValueError("只能移除当前剧本的地点通道")
    removed = set(removed)
    n.edges = [e for i,e in enumerate(n.edges) if i not in removed]
    existing = {(e.from_id,e.to_id) for e in n.edges if e.type in MOVES}
    existing.update((e.to_id,e.from_id) for e in n.edges if e.type in MOVES and e.bidirectional)
    used = {e.id for e in n.edges}
    for i, change in enumerate(added):
        if not isinstance(change,list) or len(change)!=3 or not all(isinstance(x,str) for x in change):
            raise ValueError("请重新选择通道")
        src,dst,kind = change
        both = kind=="adjacent"
        if (src not in places or dst not in places or src==dst or kind not in {"adjacent","leads_to"}
                or places[src].kind=="ending" or (both and places[dst].kind=="ending")):
            raise ValueError("请核对起点、终点与方向")
        pairs = {(src,dst),(dst,src)} if both else {(src,dst)}
        if existing & pairs:
            raise ValueError("已有相同方向的通道，请移除重复项")
        existing.update(pairs)
        key = f"keeper_route_{i}"
        while key in used:
            key += "_"
        used.add(key)
        n.edges.append(NarrativeEdge.from_dict({"id":key,"from":src,"to":dst,"type":kind,"hard":False,
                       "bidirectional":both,"visibility":"kp_only","source":"manual","label":"主持人核对"}))
    checked=validate_bundle(n)
    counts=dict(edges=len(n.edges),error_count=checked.error_count,warning_count=checked.warning_count)
    return n.to_dict(),counts
