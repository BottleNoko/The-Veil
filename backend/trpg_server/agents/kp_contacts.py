"""Names the acting investigator has encountered, never the scenario's cast list."""
from collections import Counter

from trpg_server.agents import map_sightings as sightings
from trpg_server.agents.narrative.model import VISIBILITY_KP_ONLY


def contacts(runtime, dialogue, place, detail) -> tuple[list[str], list[str]]:
    """Return confirmed contacts and previously seen contacts not confirmed here.

    The second list cannot establish where someone went. Use only public names
    from the character's observations, never a graph title or an NPC's real name.
    """
    if not runtime or not dialogue or not place or dialogue.runtime is not runtime:
        return [], []
    info = runtime.room_info
    if dialogue.scenario != str(info.get("scenario_id") or "") or dialogue.epoch != info.get("dialogue_epoch"):
        return [], []
    uid = str(dialogue.user_id)
    observers = sightings._observers(runtime, dialogue.details)
    observer = observers.get(uid)
    detail = detail or ""
    if not observer or observer[1:] != (place, detail):
        return [], []
    snapshot = dialogue.sightings.get(uid)
    if dialogue.sightings and (not isinstance(snapshot, dict) or snapshot.get("card") != observer[0]):
        return [], []

    # Old saves predate per-NPC room details. Do not infer the subroom when
    # investigators in the same building are in different rooms.
    shared = sightings._shared(observers, place, detail)
    people = {}
    for person in dialogue.people:
        if not person.get("name") or not sightings.same_spot(person, place, detail, shared=shared):
            continue
        people[sightings._key(person)] = person

    records = {}

    def register(key, name, here):
        if (not isinstance(key, str) or not isinstance(name, str)
                or not sightings._LABEL.fullmatch(name) or name.casefold() in dialogue.players):
            return
        if not key.startswith("spoken:"):
            npc = runtime.node(key)
            if not npc or npc.kind != "npc" or npc.visibility == VISIBILITY_KP_ONLY:
                return
        records[key] = (name, here)

    if dialogue.sightings:
        rows = snapshot.get("rows")
        for row in rows if isinstance(rows, list) else ():
            if not isinstance(row, dict) or not isinstance(row.get("key"), str):
                continue
            if row.get("state") not in ("visible", "last_seen", "fleeing", "lost"):
                continue
            person = people.get(row["key"])
            here = (row["state"] == "visible" and row.get("location_id") == place
                    and row.get("detail", "") == detail and person is not None
                    and sightings._current(runtime, person))
            # A successful in-turn tool may bring an already known NPC back.
            # Neither an attitude change nor the building alone proves subroom access.
            if not here and not detail and row["key"] in dialogue.tools.get("updated_contacts", ()):
                state = (runtime.narrative.get("npc_state") or {}).get(row["key"]) or {}
                here = (state.get("location") == place and state.get("visible") is True
                        and sightings._current(runtime, {"id": row["key"], "at": place}))
            register(row["key"], row.get("name"), here)
    else:
        for key, person in people.items():
            register(key, sightings._label(person), sightings._current(runtime, person))

    # The current turn can move a confirmed follower before the map checkpoint
    # is refreshed. An explicitly resolved interlocutor may also be new.
    for person in [*dialogue.companions, dialogue.selected]:
        if (person and sightings.same_spot(person, place, detail, shared=shared)
                and sightings._current(runtime, person)):
            register(sightings._key(person), sightings._label(person), True)

    # Do not conflate two identities with the same public alias.
    counts = Counter(name.casefold() for name, _ in records.values())
    present, absent = [], []
    for name, here in records.values():
        if counts[name.casefold()] == 1:
            (present if here else absent).append(name)
    return present, absent
