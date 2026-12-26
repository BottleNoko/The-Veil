"""Per-investigator observations from reviewed KP narration.

The server's NPC state can invalidate an observation. It is never a source
of names, destinations or directions for the player map.
"""
import hashlib
import logging
import re

from trpg_server.agents import kp_continuity as kp, scene_travel
from trpg_server.agents.narrative.model import VISIBILITY_KP_ONLY

log = logging.getLogger(__name__)
_DIRECTION = re.compile(r"(?:向|朝|往|奔向|跑向|逃向)着?(东北|东南|西北|西南|东|西|南|北)(?=[面侧方边奔逃跑冲去走转拐沿，。！？\s]|$)")
_ENTER = re.compile(r"(?:走进|进入|冲进|跑进|奔入|逃进|钻进|躲进|溜进|拐进)(?:了)?([^，。！？；\n]{2,22})")
_FLEE = re.compile("跑|逃|冲|奔|溜|钻进|拐进")
_LOST = re.compile("消失|看不见|不见了|没了踪影|失去踪迹|失去.{0,6}视野|甩开|无影无踪|再也看不到")
_SEARCH = re.compile("追赶|追上|追踪|追逐|跟踪|侦[察查]|打听|行踪|下落|去向|找人")
_LABEL = re.compile(r"[一-鿿·]{2,12}|[A-Za-z][A-Za-z.'-]{1,24}")
_HISTORY = 24
_GHOST_TURNS = 2


def _turn(runtime):
    return max(0, int((runtime.narrative.get("clock") or {}).get("turn") or 0))


def _observers(runtime, details):
    """Room roles alone (including owner) never entitle a spectator to a PC view."""
    keys = scene_travel.party_keys(runtime.room_info, runtime.narrative)
    observers = {}
    for uid, member in scene_travel.card_members(runtime.room_info).items():
        actor = keys.get(uid)
        place = scene_travel.actor_place(runtime.narrative, actor)
        if not place:
            continue
        card = member["character_card"]
        detail = scene_travel.detail_at(details, actor, place)
        observers[uid] = (str(card.get("id") or card["name"]), place, detail)
    return observers


def _shared(observers, place, detail):
    return bool(place) and {spot for _, loc, spot in observers.values() if loc == place} == {detail or ""}


def shared_detail(runtime, details, place, detail):
    """A legacy contact with no subroom is assignable only in an unsplit space."""
    return _shared(_observers(runtime, details), place, detail)


def same_spot(person, place, detail, *, shared=False):
    """An explicit empty detail means the main location, not every subroom."""
    return bool(place and person.get("place") == place and
                (person["detail"] == (detail or "") if "detail" in person else shared))


def _label(person):
    # Prefer the NPC's own public introduction. Never expand a short name from the script.
    return person.get("introduced") or person["name"]


def _key(person):
    return person.get("id") or "spoken:" + _label(person).casefold()


def _current(runtime, person):
    if person.get("gone"):
        return False
    npc_id = person.get("id")
    if not npc_id:
        return True
    node = runtime.node(npc_id)
    entry = (runtime.narrative.get("npc_state") or {}).get(npc_id) or {}
    return (node and node.visibility != VISIBILITY_KP_ONLY and not kp.npc_unavailable(entry)
            and entry.get("location") == person.get("at")
            and (runtime.node_visible(npc_id) or entry.get("visible") is True))


def _observation(runtime, person, sentence, turn, detail):
    place = person["place"]
    state, direction = "visible", ""
    if person.get("gone"):
        state = "fleeing" if _FLEE.search(sentence) and not _LOST.search(sentence) else "last_seen"
        bearing = _DIRECTION.search(sentence)
        if bearing:
            direction = "向" + bearing[1]
        # Seeing someone enter a public building confirms its entrance, not their room.
        entered = _ENTER.search(sentence)
        if entered and not _LOST.search(sentence[:entered.start()]):
            _, dest = scene_travel.destination("去" + entered[1], runtime.bundle)
            if dest and scene_travel._public_site(runtime, runtime.node(dest)):
                place, detail = dest, "门口"
    return dict(key=_key(person), name=_label(person), location_id=place, detail=detail,
                direction=direction, state=state, turn=turn)


def _local(people, runtime, place, detail, shared):
    return {_key(p): p for p in people if same_spot(p, place, detail, shared=shared)
            and _current(runtime, p)}


def confirm_follow(dialogue):
    """Reacquire only a witnessed nearby departure on a confirmed follow turn.

    Called before the KP prompt. Checkpoint rows are shared with prior history,
    so replace the speaker's changed snapshot instead of mutating saved rows.
    """
    detail = dialogue.tools.get("follow_detail")
    if not detail or not dialogue.sightings:
        return
    uid = str(dialogue.user_id)
    snapshot = dialogue.sightings.get(uid)
    runtime = dialogue.runtime
    observer = _observers(runtime, dialogue.details).get(uid)
    if (not observer or not isinstance(snapshot, dict) or snapshot.get("card") != observer[0]
            or detail != observer[2] or not isinstance(snapshot.get("rows"), list)):
        return
    _, place, _ = observer
    here = _local(dialogue.people, runtime, place, detail, shared=False)
    rows = list(snapshot["rows"])
    turn = _turn(runtime)
    for i, row in enumerate(rows):
        if (isinstance(row, dict) and row.get("local_move") is True and row.get("state") == "last_seen"
                and row.get("location_id") == place and row.get("detail") == detail
                and isinstance(row.get("turn"), int) and 0 <= turn - row["turn"] <= _GHOST_TURNS
                and isinstance(row.get("key"), str) and row["key"] in here):
            rows[i] = dict(row, state="visible", turn=turn)
            rows[i].pop("local_move")
    dialogue.sightings[uid] = dict(snapshot, rows=rows)


def _update(dialogue):
    runtime = dialogue.runtime
    turn = _turn(runtime)
    observers = _observers(runtime, dialogue.details)
    speaker = observers.get(str(dialogue.user_id))
    observations = [(p, "") for p in dialogue.companions] + dialogue.observed
    current = {}
    for uid, (card, place, detail) in observers.items():
        shared = _shared(observers, place, detail)
        previous = dialogue.sightings.get(uid) or {}
        rows = previous.get("rows", []) if previous.get("card") == card else []
        records = {s["key"]: dict(s) for s in rows}
        # Migrate the old conversation checkpoint only where the contact was present.
        if not dialogue.sightings:
            for person in _local(dialogue.initial_people, runtime, place, detail, shared).values():
                records[_key(person)] = _observation(runtime, person, "", max(0, turn - 1), detail)
        here = _local(dialogue.people, runtime, place, detail, shared)
        for key, row in records.items():
            if row["state"] == "visible" and (key not in here or row["location_id"] != place
                                              or row.get("detail") != detail):
                row["state"] = "last_seen"
        if speaker and (place, detail) == speaker[1:]:
            for person, sentence in observations:
                # Seeing someone enter an alley is evidence of a departure,
                # not ongoing visibility from the street.
                destination = person.get("detail")
                moved = (destination and destination != detail and person.get("place") == place
                         and destination == (dialogue.cue or {}).get("detail")
                         and not person.get("gone") and destination in sentence)
                if not moved and not same_spot(person, place, detail, shared=shared):
                    continue
                key = _key(person)
                # A self-introduction supersedes the descriptive contact ("女人").
                records.pop("spoken:" + person["name"].casefold(), None)
                records.pop(key, None)
                records[key] = _observation(runtime, person, sentence, turn, detail)
                if moved:
                    records[key].update(detail=destination, state="last_seen", local_move=True)
        current[uid] = {"card": card, "rows": list(records.values())[-_HISTORY:]}
    return current


def observe_turn(dialogue, content, dialogue_prose):
    """Run once, *after* Dialogue.observe and the story-clock commit. No extra file writes."""
    if not dialogue or not dialogue_prose or kp._RECAP.search(content):
        return
    try:
        dialogue.sightings = _update(dialogue)
    except (AttributeError, TypeError, KeyError, ValueError, IndexError):
        log.warning("Invalid local map observation; skipping this turn", exc_info=True)


def visible(runtime, uid, checkpoint):
    """Return a public allowlist only. Never send dialogue checkpoints to a browser."""
    if not runtime or not isinstance(checkpoint, dict):
        return []
    if (checkpoint.get("scenario") != str(runtime.room_info.get("scenario_id") or "")
            or checkpoint.get("epoch") != runtime.room_info.get("dialogue_epoch")):
        return []
    try:
        return _visible(runtime, str(uid), checkpoint)
    except (AttributeError, TypeError, KeyError, ValueError, IndexError):
        log.warning("Invalid map contact checkpoint", exc_info=True)
        return []


def _visible(runtime, uid, point):
    observers = _observers(runtime, scene_travel.bound_details(runtime, point))
    observer = observers.get(uid)
    if not observer:
        return []
    card, place, detail = observer
    turn = _turn(runtime)
    here = _local(point.get("people") or [], runtime, place, detail, _shared(observers, place, detail))
    snapshots = point.get("sightings")
    if snapshots:
        snapshot = snapshots.get(uid) or {}
        if snapshot.get("card") != card:
            return []
        rows = snapshot["rows"]
    else:
        rows = [_observation(runtime, p, "", turn, detail) for p in here.values()]
    public = []
    for row in reversed(rows[-_HISTORY:]):
        name = row["name"]
        node = runtime.node(row["location_id"])
        if (not node or not runtime.node_visible(node.id) or not _LABEL.fullmatch(name)
                or node.visibility == VISIBILITY_KP_ONLY):
            continue
        age = max(0, turn - int(row["turn"]))
        state = row["state"]
        if state == "visible" and (row["key"] not in here or row["location_id"] != place
                                   or row.get("detail") != detail):
            state = "last_seen"
        if state == "fleeing" and age:
            state = "last_seen"
        if state == "last_seen" and age > _GHOST_TURNS:
            state = "lost"
        if state not in ("visible", "fleeing", "last_seen", "lost"):
            continue
        key = "npc-" + hashlib.sha256(name.casefold().encode()).hexdigest()[:16]
        public.append(dict(id=key, name=name, location_id=node.id, state=state, age=age,
                           direction=row["direction"], detail=row["detail"]))
    return public


def guidance(dialogue, content):
    """Only information available to the acting PC may guide a pursuit."""
    if not dialogue or kp._RECAP.search(content):
        return ""
    rows = visible(dialogue.runtime, dialogue.user_id, dialogue.checkpoint())
    missing = [row for row in rows if row["state"] != "visible"]
    targets = [row for row in missing if row["name"] in content]
    search = _SEARCH.search(content)
    if not search and not targets:
        return ""
    if search and not targets and len(missing) == 1 and re.search("追[上赶踪逐]?(?:他|她|对方)|追上去", content):
        targets = missing
    hints = []
    for row in targets[:3]:
        node = dialogue.runtime.node(row["location_id"])
        title = scene_travel._public_title(node.title) if scene_travel._public_site(dialogue.runtime, node) else ""
        spot = (title + row["detail"]) or "上次见面处"
        hints.append(f"{row['name']}最后目击在{spot}，{row['direction'] or '去向不明'}，距今{row['age']}轮。")
    if not hints and not search:
        return ""
    return ("".join(hints) + "最后目击不代表当前所在。按距离、视野、遮挡和对方速度判断追赶能否成功，"
            "需要时先做追逐、追踪、侦查或交涉检定。只描述该调查员确实看到、听到的动向，"
            "失去视线不能透出暗中去向。查访或追赶意图不等于已到达，也不能让离场者隔空应答。")
