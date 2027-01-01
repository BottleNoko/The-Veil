"""Player-facing CoC geography. No tactical services, model calls or story writes."""
from collections import defaultdict
from functools import lru_cache
import hashlib
import math
from pathlib import Path
import re
from urllib.parse import quote, unquote

from trpg_server.agents import map_locations, map_sightings, scene_travel
from trpg_server.agents.narrative.runtime import NarrativeRuntime
from trpg_server.agents.narrative.state_store import narrative_from_room_state
from trpg_server.agents.narrative.store import build_index, load_bundle, scenario_dir_for_descriptor
from trpg_server.agents.room_state import load_room_state
from trpg_server.agents.tools.private_intel import branch
from trpg_server.json_store import read_json
from trpg_server.scenario_store import load_scenario_by_id

# The inked public town guides have been registered by hand. An edited image
# must never inherit another image's coordinates, even at the same URL.
_GUIDES = {
    **map_locations._CALIBRATION,
    "0f9c42f94d0d5524819872d2b98a51efd2f536315252b31ce552c480c3c11669": {
        "镇口海堤": (798, 583), "主街": (465, 465), "拉斯蒂格湾警局": (183, 237),
        "海港咖啡馆": (505, 532), "老塔下的海滩": (1040, 593), "老灯塔外": (1396, 273),
    },
}
_PUBLIC = ("public", "player_visible")


def _rows(data):
    return (r for r in data if isinstance(r, dict)) if isinstance(data, list) else ()


def _obj(value):
    return value if isinstance(value, dict) else {}


def _digest(data):
    return hashlib.sha256(data.encode()).hexdigest()


@lru_cache(maxsize=32)
def _file_digest(path, size, changed, inode):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _image_name(directory, config):
    url = unquote(str(config.get("background_url") or ""))
    return url.removeprefix(f"/assets/scenarios/{directory.name}/")


def _asset(directory, config):
    """Accept only an existing local player image in this scenario's assets."""
    name = _image_name(directory, config)
    parts = name.split("/")
    if (len(parts) < 2 or parts[0] != "assets" or len(name) > 512
            or not re.search(r"\.(?:png|jpg|jpeg|webp)$", name, re.I)
            or any(p in ("", ".", "..") or p.casefold() == "trigger-content"
                   or re.search(r"[\\?#:%\x00-\x1f]", p) for p in parts)):
        return None
    try:
        path = directory
        for part in parts:
            path = path / part
            if path.is_symlink():
                return None
        stat = path.stat()
        if not path.is_file() or not 0 < stat.st_size <= 24 * 1024 * 1024:
            return None
        digest = _file_digest(path, stat.st_size, stat.st_ctime_ns, stat.st_ino)
    except OSError:
        return None
    # A drawing without an audience is not proof of player access. Only the two
    # reviewed legacy town guides predate the explicit audience field.
    if config.get("visibility", "public" if digest in _GUIDES else None) not in _PUBLIC:
        return None
    # Imported approvals cover these exact bytes. A file overwritten outside
    # the editor has not been reviewed, even if its URL is identical.
    if config.get("atlas_sha256", digest) != digest:
        return None
    return "/assets/scenarios/" + quote(directory.name + "/" + name, safe="/-._"), digest


def _number(v, limit=100_000):
    return type(v) in (int, float) and 0 <= v <= limit and math.isfinite(v)


def _confirmed(config, known, width, height):
    hidden = {t.get("id") for t in _rows(config.get("marker_types"))
              if isinstance(t.get("id"), str) and t.get("visibility") not in _PUBLIC}
    for mark in _rows(config.get("markers")):
        key = str(mark.get("location_id") or "")
        if (key not in known or mark.get("confirmed") is not True or mark.get("visibility") not in _PUBLIC
                or str(mark.get("type")) in hidden or (mark.get("poi_id") and str(mark["poi_id"]) != key)):
            continue
        x, y, w, h = [mark.get(k) for k in ("x", "y", "w", "h")]
        if all(_number(v) for v in (x, y, w, h)) and w and h and x + w <= width and y + h <= height:
            yield key, ((x + w / 2) / width, (y + h / 2) / height)


def images(configs, directory, places, location, info):
    """Group repeated uses of a sheet and withhold ambiguous anchors."""
    sheets = {}
    coords = defaultdict(lambda: defaultdict(set))
    by_name = defaultdict(list)
    for key, place in places.items():
        by_name[place["title"]].append(key)
    denied = {_image_name(directory, c) for c in configs.values()
              if isinstance(c, dict) and (c.get("visibility", "public") not in _PUBLIC or c.get("exploration"))}
    for key in places:
        config = _obj(configs.get(key))
        if not config or _image_name(directory, config) in denied:
            continue
        asset = _asset(directory, config)
        if not asset:
            continue
        url, digest = asset
        width, height = config.get("width"), config.get("height")
        if not all(type(v) is int and 0 < v <= 100_000 for v in (width, height)):
            width = height = 0
        image_key = _digest("|".join([branch(info), url, digest]))
        sheet = sheets.setdefault(image_key, dict(id=image_key, url=url, width=width, height=height,
                                                   points={}, sites=[], guide=digest in _GUIDES))
        sheet["sites"].append(key)
        if (sheet["width"], sheet["height"]) != (width, height):
            sheet["width"] = sheet["height"] = 0
        if (width, height) == (1536, 1024):
            for title, (x, y) in _GUIDES.get(digest, {}).items():
                keys = by_name.get(title, ())
                if len(keys) == 1:
                    coords[image_key][keys[0]].add((x / width, y / height))
        for target, xy in _confirmed(config, places, width, height):
            coords[image_key][target].add(xy)
    for ref, sheet in sheets.items():
        if sheet["width"] and sheet["height"]:
            sheet["points"] = {k: list(next(iter(v))) for k, v in coords[ref].items() if len(v) == 1}
        sheet["label"] = "区域图" if len(sheet["sites"]) > 1 else places[sheet["sites"][0]]["title"]
    parent = places.get(location, {}).get("parent")
    return sorted(sheets.values(), key=lambda s: (location not in s["sites"], location not in s["points"],
                                                   parent not in s["sites"], -len(s["sites"])))


def _obscured(room_dir):
    """Respect pre-existing manual fog without requiring any tabletop plugin."""
    root = room_dir / "plugins" / "veil-map"
    current = root / "scenes" / "active.json"
    if not current.exists():
        if (root / "scenes").is_dir() and any((root / "scenes").iterdir()):
            return True
        legacy = root / "map.json"
        if not legacy.exists():
            return False
        saved = read_json(legacy, default=None)
    else:
        key = str(_obj(read_json(current, default={})).get("scene_id", ""))
        if key == "__closed__":
            return False
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", key):
            return True
        path = current.parent / key
        gen = str(_obj(read_json(path / "active.json", default={})).get("generation", ""))
        if not re.fullmatch(r"g-\d{6,}", gen):
            return True
        saved = read_json(path / gen / "fog.json", default=None)
    return not isinstance(saved, dict) or bool(_obj(saved.get("fog")).get("enabled"))


def _roads(bundle, known):
    seen = set()
    for edge in bundle.edges:
        a, b = edge.from_id, edge.to_id
        if a not in known or b not in known or not map_locations.public_road(edge):
            continue
        if (a, b) not in seen:
            seen.add((a, b))
            if edge.bidirectional:
                seen.add((b, a))
            yield dict(start=a, end=b, both=bool(edge.bidirectional))


def _empty(uid, reason):
    return dict(self=uid, reason=reason, location="", places=[], roads=[], sheets=[], members=[], npcs=[],
                personal=False, opening=False)


def _contacts(runtime, uid, checkpoint, known):
    for row in map_sightings.visible(runtime, uid, checkpoint):
        if row["location_id"] in known:
            item = {k: row[k] for k in ("id", "name", "state", "age", "direction", "detail")}
            yield dict(item, location=row["location_id"])


def snapshot(directory, info, uid, scenarios, *, keeper_view=False):
    """Read only the viewer's committed perspective. Called under the room lock."""
    sid = info.get("scenario_id")
    if not sid:
        return _empty(uid, "unbound")
    path, scenario = load_scenario_by_id(Path(scenarios), sid, info.get("scenario_version"))
    if not path or not scenario:
        return _empty(uid, "unavailable")
    folder = scenario_dir_for_descriptor(path)
    if folder == Path(scenarios).resolve() or not folder.is_relative_to(Path(scenarios).resolve()):
        return _empty(uid, "unavailable")
    state = load_room_state(directory)
    story = narrative_from_room_state(state)
    bundle = load_bundle(folder)
    configs = _obj(scenario.get("map_config"))
    if _obscured(directory) or (state.get("combat") or {}).get("active"):
        return _empty(uid, "tabletop")
    if not bundle or not bundle.nodes:
        if not keeper_view:
            from trpg_server import keeper
            member = keeper.players(info).get(uid)
            place = None
            if member and not member.get("character_card_paused"):
                actor = scene_travel.party_keys(info, story).get(uid)
                place = scene_travel.actor_place(story, actor)
            if place:
                story["location"] = place
            elif story.get("party_split"):
                return _empty(uid, "split")
        return _legacy(scenario, {**story, "party_split": False}, uid, configs, folder, info)
    if (info.get("scenario_version") and bundle.scenario_version
            and str(info["scenario_version"]) != str(bundle.scenario_version)):
        return _empty(uid, "unavailable")
    opening = not story.get("location") and not story.get("party_locations")
    if opening:
        story["location"] = (bundle.start or {}).get("location_id")
    if keeper_view:
        # The keeper must retain control after separating the party. Never reuse this projection for players.
        location = str(story.get("location") or "")
        if _obj(configs.get(location)).get("exploration"):
            return _empty(uid, "tabletop")
        places = {node.id: dict(id=node.id, title=node.title or node.id, parent="")
                  for node in bundle.nodes if node.kind in ("location", "area")
                  and not _obj(configs.get(node.id)).get("exploration")}
        return dict(self=uid, location=location if location in places else "", personal=False,
                    opening=opening, members=[], places=list(places.values()), roads=list(_roads(bundle, places)),
                    npcs=[], sheets=images(configs, folder, places, location, info), graph=True)
    # Observers and suspended cards may retain their previous character data.
    # Exclude them before computing either the viewer's focus or party positions.
    info = {**info, "members": [m for m in _rows(info.get("members"))
                                if not m.get("character_card_paused") and not m.get("is_spectator")
                                and m.get("room_role") not in ("spectator", "observer")]}
    actors = scene_travel.party_keys(info, story)
    actor = actors.get(uid)
    personal = bool(actor and scene_travel.actor_place(story, actor) and not opening)
    if personal:
        scene_travel.focus(story, actor)
    elif story.get("party_split") or len(set((story.get("party_locations") or {}).values())) > 1:
        # In a split party a spectator has no investigator's private position.
        return _empty(uid, "split")
    location = str(story.get("location") or "")
    if _obj(configs.get(location)).get("exploration"):
        return _empty(uid, "tabletop")
    runtime = NarrativeRuntime(bundle=bundle, index=build_index(bundle), narrative=story, scenario=scenario,
                               room_id=info["id"], room_dir=directory, room_info=info)
    point, history = None, []
    if personal:
        from trpg_server.routes.chat_helpers import _load_history
        _, history = _load_history(uid, room_id=info["id"], agent_id="kp")
        point = scene_travel._scene_hint(history, runtime)
    result = map_locations.project(runtime, uid, point, investigation=True,
                                   history=history if point else []) if personal else None
    if result:
        places = {p["id"]: p for p in result["places"]}
        members = result["members"]
    else:
        node = bundle.node_map.get(location)
        if personal or (node and (node.visibility != "public" or node.spoiler_level or node.reveal_when)):
            return _empty(uid, "unknown")
        titles, parents = map_locations._known(runtime, location, set(), investigation=True)
        places = map_locations.investigation_places(titles, parents)
        members = []
    if location and location not in places:
        return _empty(uid, "unknown")
    roads = list(_roads(bundle, places))
    for road in roads:
        for a, b in [(road["start"], road["end"])] + ([(road["end"], road["start"])] if road["both"] else []):
            title = places[b]["title"]
            if (a == location and personal and bundle.node_map[b].kind == "location"
                    and map_locations._ACTION.fullmatch(title) and not scene_travel._CONTROL.search(title)):
                places[b]["action"] = "去" + title
    return dict(self=uid, location=location, personal=personal, opening=opening, members=members,
                places=list(places.values()), roads=roads, npcs=list(_contacts(runtime, uid, point, places)),
                sheets=images(configs, folder, places, location, info))


def _legacy(scenario, state, uid, configs, folder, info):
    """No graph: only explicitly public scene names, no chapter-order itinerary."""
    if state.get("party_split"):
        return _empty(uid, "split")
    result = _empty(uid, "unknown")
    places = {}
    for row in _rows(scenario.get("modules")):
        key = str(row.get("id") or "")
        title = scene_travel._public_title(str(row.get("title") or ""))
        if (not key or not title or row.get("visibility") != "public" or row.get("spoiler_level")
                or row.get("module_type") not in ("scene", "location") or row.get("reveal_when")
                or scene_travel._UNSAFE.search(title)):
            continue
        places[key] = dict(id=key, title=title[:64], parent="")
    location = str(state.get("location") or "")
    if location not in places:
        location = ""
    if places:
        result.update(reason="", location=location, places=list(places.values()),
                      sheets=images(configs, folder, places, location, info))
    return result
