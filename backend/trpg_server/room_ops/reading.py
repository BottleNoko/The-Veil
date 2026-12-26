"""Derive reading time and co-located readers from committed game state."""
from collections import defaultdict
from types import SimpleNamespace
import re

from trpg_server.agents.room_state import load_room_state
from trpg_server.room_ops import teams


def pace(info):
    if info.get("kp_control") == "human_assisted":
        return "off"
    return (info.get("house_rules") or {}).get("multiplayer_pace", "standard")


def duration(content, *, opening=False, discovery=False, relaxed=False):
    """Chinese prose length is a fallback when the turn has no structured cues."""
    text = re.sub(r"\s+", "", content)
    if opening or len(text) >= 350:
        seconds = 45
    elif discovery or len(text) >= 160 or re.search(
            r"抵达|来到了|走进了|映入眼帘|推门而入|新场景|关键线索|发现了?一|关键证据|重要线索", text):
        seconds = 30
    elif len(text) > 22 or re.search(r"[「『“”」』]|说道|回答道", text):
        seconds = 15
    else:
        seconds = 5
    return seconds * (2 if relaxed else 1)


def scene_groups(directory, info, readers):
    """Use KP positions, including subrooms, never manually dragged map tokens.

    Read the shared checkpoint once when collecting a new group, not on polls.
    An unassigned card in a split party must not inherit the narrator's location.
    """
    from trpg_server.agents import scene_travel
    from trpg_server.routes.chat_helpers import _load_history

    state = load_room_state(directory)
    if (state.get("combat") or {}).get("active"):
        return []
    story = state.get("narrative") or {}
    members = scene_travel.card_members(info)
    teams_by_uid = {uid: teams.label(m) for uid, m in members.items()}
    runtime = SimpleNamespace(room_info=info, narrative=story)
    history = _load_history(None, room_id=info["id"], agent_id="kp")[1] if story else []
    hint = scene_travel._scene_hint(history, runtime)
    details = scene_travel.bound_details(runtime, hint)
    keys = scene_travel.party_keys(info, story)
    groups = defaultdict(set)
    for uid in readers:
        key = keys.get(uid)
        place = scene_travel.actor_place(story, key)
        if not key or (not place and (story.get("party_split") or story.get("party_locations"))):
            continue
        team = teams_by_uid.get(uid)
        if team and team != teams.SOLO:
            groups[team, place, scene_travel.detail_at(details, key, place)].add(uid)
    return list(groups.values())
