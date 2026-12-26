"""Read-only, player-scoped projection of narrative locations for the room map.

Travel remains a KP decision. Editor graph layout, chapter order and token spawn
positions are never used as geographic coordinates.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from functools import lru_cache
import hashlib
import math
from pathlib import Path
import re
from urllib.parse import unquote

from trpg_server.agents import scene_travel as travel
from trpg_server.agents.narrative import mapgraph
from trpg_server.agents.narrative.guards import forbidden_entries

_ROOM = re.compile(r"(?:\d+\s*号?房(?:间)?|卧室|书房|浴室|地下室|阁楼|后屋|档案室|储藏室|客房|走廊|楼梯间)$")
_BUILDING = re.compile(r"酒店|旅馆|宾馆|旅店|客栈|旅社|公寓|招待所|宅邸|大楼|医院|大堂|大厅")
_LANDMARK = re.compile(r"报社|邮局|警察局|警局|酒店|旅馆|客栈|图书馆|古董店|车站|教堂|商店|医院|学校|仓库|咖啡馆")
_ACTION = re.compile(r"[\w 《》·一-鿿\-]{2,44}")
# Pixel coordinates read from the labels on a legacy player-facing town guide.
# An edited/replaced image, even under the same filename, cannot inherit them.
_CALIBRATION = {
    "ef71c1aee00b5e60c14a9069a96e8738212a6a7c5691297dae3885f9b51f298f": {
        "雪中的主街": (796, 659), "杜汉姆酒店大堂": (220, 487), "邮局": (437, 469),
        "《公报》报社": (646, 455), "警察局": (867, 445), "追忆古物": (1198, 419),
    }
}


def _dict(value):
    return value if isinstance(value, dict) else {}


def _rows(value):
    return (x for x in value if isinstance(x, dict)) if isinstance(value, list) else ()


def _number(value, default=0):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return number if math.isfinite(number) else default


@lru_cache(maxsize=16)
def _calibration(path, mtime, size, inode):
    with path.open("rb") as source:
        return _CALIBRATION.get(hashlib.file_digest(source, "sha256").hexdigest(), {})


def _image_points(config, directory):
    if not directory or (config.get("width"), config.get("height")) != (1536, 1024):
        return {}
    # Never fetch URLs or open a path outside this script's own imported assets.
    folder = Path(directory)
    url = unquote(str(config.get("background_url") or ""))
    relative = url.removeprefix(f"/assets/scenarios/{folder.name}/")
    if not relative.startswith("assets/"):
        return {}
    name = relative.removeprefix("assets/")
    if not re.fullmatch(r"[\w.-]+\.jpe?g", name, re.I):
        return {}
    path = folder / "assets" / name
    try:
        if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
            return {}
        stat = path.stat()
        if stat.st_size > 2_000_000:
            return {}
        return _calibration(path, stat.st_mtime_ns, stat.st_size, stat.st_ino)
    except OSError:
        return {}


def _known(runtime, location, occupied):
    """Show public roads and known interiors. No inferred edges through locked rooms."""
    bundle, state = runtime.bundle, runtime.narrative
    forbidden = {entry["name"] for entry in forbidden_entries(bundle, state)}
    titles, parents = {}, {}
    nodes = bundle.node_map
    visited = {str(key) for key in state.get("visit_log") or []}
    visited.update(k for k, v in _dict(state.get("node_status")).items() if v in ("active", "completed", "visited"))
    for node in bundle.nodes_of("location", "area"):
        if node.spoiler_level or node.scene_role == "ending":
            continue
        if node.visibility != "public" and (node.id != location or not runtime.node_visible(node.id)):
            continue
        if node.id != location and node.access != "free":
            continue
        if node.is_poi and node.id != location and not mapgraph.poi_discovered(state, node):
            continue
        if not node.title:
            continue
        title = travel._public_title(mapgraph.poi_label(node) if node.is_poi else node.title)
        if (not title or travel._UNSAFE.search(title) or re.search(r"尾声|终章|结案|大结局", title)
                or any(word in title for word in forbidden)):
            continue
        parent = mapgraph.poi_area_id(node) if node.is_poi else node.parent
        if parent and (parent not in nodes or (nodes[parent].visibility != "public" and not runtime.node_visible(parent))):
            continue
        titles[node.id] = title[:64]
        if parent and nodes[parent].kind in ("area", "location"):
            parents[node.id] = parent

    # Reject dangling, hidden and cyclic ancestry, even for a public child.
    for key in list(titles):
        cursor, ancestors = key, set()
        while cursor in parents:
            cursor = parents[cursor]
            if cursor in ancestors or cursor not in titles:
                titles.pop(key, None)
                break
            ancestors.add(cursor)
    roads = defaultdict(set)
    for edge in bundle.edges_of("adjacent", "portal", "leads_to"):
        if (edge.visibility != "public" or edge.hard or edge.condition or edge.reveal_when
                or edge.from_id not in titles or edge.to_id not in titles):
            continue
        roads[edge.from_id].add(edge.to_id)
        if edge.bidirectional:
            roads[edge.to_id].add(edge.from_id)

    # A visited prologue or chapter is not a destination. A previous site must
    # belong to the geographic graph or be an explicitly discovered POI.
    prior = {key for key in titles if (key in visited and key in roads)
             or (nodes[key].is_poi and mapgraph.poi_discovered(state, nodes[key]))}
    known = (prior | occupied | {location}).intersection(titles)
    # Older authored graphs have no parent field for room numbers. Require a
    # unique direct entrance, never guess a building from titles or node order alone.
    for key in list(known):
        if key not in parents and _ROOM.search(titles[key]) and len(roads[key]) == 1:
            lobby = next(iter(roads[key]))
            if _BUILDING.search(titles[lobby]) and lobby not in parents:
                parents[key] = lobby
    todo = list(known)
    while todo:
        here = todo.pop()
        for target in roads[here] | ({parents[here]} if here in parents else set()):
            if target in known:
                continue
            node = nodes[target]
            if target != parents.get(here) and (node.access != "free" or node.reveal_when
                                               or _ROOM.search(titles[target]) or node.is_poi):
                continue
            known.add(target)
            todo.append(target)
    return {k: v for k, v in titles.items() if k in known}, parents


def _marker_points(config, titles):
    """Prefer explicit associations. Duplicate labels or markers are ambiguous."""
    width, height = _number(config.get("width")), _number(config.get("height"))
    if width <= 0 or height <= 0:
        return {}
    public = {"public", "player_visible"}
    denied = {str(item.get("id")) for item in _rows(config.get("marker_types"))
              if item.get("visibility", "public") not in public}
    by_name = defaultdict(list)
    for key, title in titles.items():
        by_name[title].append(key)
    matches = defaultdict(list)
    for marker in _rows(config.get("markers")):
        if marker.get("visibility", "public") not in public or str(marker.get("type")) in denied:
            continue
        key = str(marker.get("poi_id") or marker.get("location_id") or "")
        if not key:
            candidates = by_name.get(str(marker.get("label") or marker.get("name") or ""), [])
            if len(candidates) != 1:
                continue
            key = candidates[0]
        if key not in titles or "x" not in marker or "y" not in marker:
            continue
        x, y, w, h = (_number(marker.get(field), None) for field in ("x", "y", "w", "h"))
        if None not in (x, y, w, h) and 0 <= x < x + w <= width and 0 <= y < y + h <= height:
            matches[key].append((x + (w - width) / 2, y + (h - height) / 2))
    return {key: values[0] for key, values in matches.items() if len(values) == 1}


def _cell_point(node, config):
    """Use the same centered, modulo-grid origin as veil-map._apply_scene_binding."""
    cell = _number(config.get("cell_px"))
    width, height = _number(config.get("width")), _number(config.get("height"))
    if cell <= 0 or width <= 0 or height <= 0 or not node.is_poi:
        return None
    center = mapgraph.poi_center(node)
    if center is None:
        return None
    grid = max(16, min(512, round(cell)))
    return tuple(grid * position + round(_number(config.get("offset_" + axis)) - size / 2) % grid
                 for axis, position, size in zip("xy", center, (width, height)))


def _maps(runtime, titles, parents, location, scenario_dir):
    """Map areas sharing a single image to one representative in this reader's view."""
    configs = _dict(runtime.scenario.get("map_config"))
    maps = {key: configs[key] for key in titles if _dict(configs.get(key))
            and configs[key].get("visibility", "public") in ("public", "player_visible")}
    by_image = {}
    for key, cfg in maps.items():
        by_image[key] = str(cfg.get("background_url") or cfg.get("background_asset_id") or key)

    def mapped(key):
        while key in parents and key not in maps:
            key = parents[key]
        return key

    current = mapped(location)
    areas = {}
    for key in [current, *maps]:
        if key in by_image:
            areas.setdefault(by_image[key], key)
    groups = {key: areas[image] for key, image in by_image.items()}
    points = defaultdict(dict)
    for key, cfg in maps.items():
        representative = groups[key]
        for title, (x, y) in _image_points(cfg, scenario_dir).items():
            if title == titles[key]:
                points[representative][key] = (x - 768, y - 512)
        points[representative].update(_marker_points(cfg, titles))
    # A single overview can label several independent sites without separate
    # per-site map configs. Only bind such a site if the image is unambiguous.
    marked_in = defaultdict(set)
    for group, markers in points.items():
        for key in markers:
            marked_in[key].add(group)
    for key, groups_with_marker in marked_in.items():
        if len(groups_with_marker) == 1 and key not in groups and key not in parents:
            groups[key] = next(iter(groups_with_marker))
    current = groups.get(current, current)
    overview = current
    if groups:
        largest = Counter(groups.values()).most_common(1)[0]
        if largest[1] > 1:
            overview = largest[0]
        for group, markers in points.items():
            if group != current and current in markers:
                overview = group
                break
        if current in parents and parents[current] in groups:
            overview = groups[parents[current]]
    places = {}
    nodes = runtime.bundle.node_map
    for key, title in titles.items():
        area = mapped(key)
        area = groups.get(area, area)
        row = {"id": key, "title": title, "parent": parents.get(key, ""), "area_id": area}
        node = nodes[key]
        if (key != location and node.kind == "location" and node.access == "free"
                and _ACTION.fullmatch(title) and not travel._CONTROL.search(title)):
            row["action"] = "去" + title
        point = points[area].get(key) or _cell_point(node, maps.get(area, {}))
        if point:
            row.update(x=point[0], y=point[1])
        if area != overview and key in points[overview]:
            x, y = points[overview][key]
            row["overview"] = {"area_id": overview, "x": x, "y": y}
        places[key] = row
    return current, overview, places


def _anchor(history, titles, location, detail):
    """Use the recent public scene, never the script, to disambiguate a local alley."""
    if detail not in ("夹道", "后巷", "小巷", "巷子"):
        return None
    matches = set()
    for item in reversed((history or [])[-6:]):
        if not isinstance(item, dict) or item.get("compact") or item.get("private") or item.get("direct_message"):
            break
        if item.get("role") != "assistant":
            continue
        body = re.sub(r'“[^”]*(?:”|$)|「[^」]*(?:」|$)|"[^"]*(?:"|$)', "", str(item.get("content") or ""))
        for sentence in re.split(r"[。！？\n]", body):
            if (not re.search("夹道|小巷|巷子|巷口|后巷", sentence)
                    or re.search("回忆|想起|听说|如果|似乎|或许|可能|曾经|昨天", sentence)):
                continue
            for name in re.findall(r"(" + _LANDMARK.pattern + r")(?:的)?后(?:窗|门|墙|院|头|面|巷|夹道)", sentence):
                for key, title in titles.items():
                    if key != location and name in title:
                        matches.add((key, name))
        if matches:
            break
    return next(iter(matches)) if len(matches) == 1 else None


def project(runtime, uid, checkpoint, *, scenario_dir=None, history=None):
    """Project only this investigator's entitled view. A spectator has no private focus."""
    uid = str(uid)
    state, info = runtime.narrative, runtime.room_info
    keys = travel.party_keys(info, state)
    counts = Counter(keys.values())
    actors = {}
    for member in info.get("members") or []:
        player = str(member.get("user_id"))
        actor = keys.get(player)
        if not actor or counts[actor] != 1 or member.get("status") not in (None, "", "active"):
            continue
        place = travel.actor_place(state, actor)
        if place:
            actors[player] = (actor, place, member["character_card"]["name"])
    if uid not in actors:
        return None
    location = actors[uid][1]
    titles, parents = _known(runtime, location, {p for _, p, _ in actors.values()})
    if location not in titles:
        return None
    area, overview, places = _maps(runtime, titles, parents, location, scenario_dir)

    point = _dict(checkpoint)
    details = {}
    if (point.get("scenario") == str(info.get("scenario_id") or "")
            and point.get("epoch") == info.get("dialogue_epoch")):
        details = travel.bound_details(runtime, point)
    members = []
    nodes = runtime.bundle.node_map
    for player, (actor, place, name) in actors.items():
        node = nodes.get(place)
        if not node or (place != location and node.visibility != "public"):
            continue
        # The group may know the building but not where a teammate is standing
        # inside it. Do not reveal an unseen room or its geometry on their behalf.
        if place != location and node.is_poi:
            if node.spoiler_level or node.access != "free":
                continue
            place = mapgraph.poi_area_id(node)
        if place not in places:
            continue
        row = {"id": player, "name": str(name)[:64], "location": place, "detail": ""}
        detail = travel.detail_at(details, actor, place)
        if place == location and detail:
            row["detail"] = detail
            anchor = _anchor(history, titles, place, detail)
            if anchor:
                row.update(anchor=anchor[0], detail=anchor[1] + "后" + ("夹道" if detail == "夹道" else "巷"))
        members.append(row)
    return {"self": uid, "location": location, "area_id": area, "overview_id": overview,
            "places": list(places.values()), "members": members}
