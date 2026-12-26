"""The player location overlay must never change game state or reveal an unvisited scene."""
from copy import deepcopy
import hashlib
import json

import pytest

from trpg_server.agents import map_locations as atlas
from trpg_server.agents.narrative.model import NarrativeBundle, NarrativeEdge, NarrativeNode
from trpg_server.agents.narrative.runtime import NarrativeRuntime
from trpg_server.agents.scene_travel import destination


def _site(key, title, **kwargs):
    return NarrativeNode(id=key, kind="location", title=title, **kwargs)


def _road(a, b, **kwargs):
    return NarrativeEdge(id=a+"-"+b, from_id=a, to_id=b, type="adjacent", bidirectional=True, **kwargs)


@pytest.fixture
def town():
    bundle = NarrativeBundle(
        scenario_id="module", topology="hybrid", topology_source="author",
        nodes=[_site("street", "雪中的主街", layout={"x": 500, "y": 200}),
               _site("hotel", "杜汉姆酒店大堂"), _site("room", "313 房"),
               _site("press", "《公报》报社", kp_notes="另有一条密道"),
               _site("post", "邮局"), _site("hideout", "山顶民宅", visibility="hidden"),
               _site("gm", "地下实验室", visibility="kp_only"),
               _site("restricted", "密封档案馆", access="gated"),
               _site("spoiler", "被害人住处", spoiler_level=1)],
        edges=[_road("street", k) for k in ("hotel", "press", "post", "hideout", "gm", "restricted", "spoiler")]
              + [_road("hotel", "room")])
    members = [{"user_id": uid, "character_card": {"id": "c"+str(uid), "name": name}}
               for uid, name in [(1, "沈知还"), (2, "福摩斯"), (5, "Edward")]]
    return NarrativeRuntime(bundle, {
        "location": "street", "party_split": True,
        "party_locations": {"沈知还": "street", "2": "street", "5": "room"},
    }, index=None, room_info={"scenario_id": "module", "members": members})


def _places(view):
    return {d["id"]: d for d in view["places"]}


def _map(**kwargs):
    return dict(width=1000, height=800, background_url="/town.jpg", **kwargs)


def test_split_room_and_alley_show_only_known_places(town):
    scene = {"scenario": "module", "details": {
        "沈知还": ["street", "夹道"], "2": ["street", "夹道"], "5": ["room", "墙角"]}}
    history = [{"role": "assistant", "content": "巷口的雪停了，报社后窗的灯还亮着。"}]
    before = deepcopy((town.narrative, scene, history))
    view = atlas.project(town, 1, scene, history=history)
    assert (town.narrative, scene, history) == before
    assert view["location"] == "street"
    assert view["members"][0] == dict(id="1", name="沈知还", location="street", anchor="press", detail="报社后夹道")
    assert view["members"][1]["detail"] == "报社后夹道"
    assert view["members"][2] == dict(id="5", name="Edward", location="room", detail="")
    assert _places(view)["room"]["parent"] == "hotel"
    assert set(_places(view)) == {"street", "hotel", "room", "press", "post"}
    assert "x" not in _places(view)["street"]
    assert "kp_notes" not in str(view) and "密道" not in str(view)
    for place in view["places"]:
        if "action" in place:
            assert destination(place["action"], town.bundle)[1] == place["id"]
    room = atlas.project(town, 5, scene, history=history)
    assert room["location"] == "room" and room["area_id"] == "hotel"
    assert all("anchor" not in m for m in room["members"])
    assert room["members"][2]["detail"] == "墙角"


@pytest.mark.parametrize("source", [
    {"role": "user", "content": "夹道就在报社后门。"},
    {"role": "assistant", "content": "“以前报社后门有一条夹道。”"},
    {"role": "assistant", "content": "夹道传来声音。报社后门挂着锁。"},
    {"role": "assistant", "content": "邮局后窗和报社后窗都对着夹道。"},
    {"role": "assistant", "content": "夹道就在报社后门。", "private": True},
])
def test_landmark_is_not_guessed_from_other_speech(town, source):
    point = {"scenario": "module", "details": {"2": ["street", "夹道"]}}
    member = atlas.project(town, 2, point, history=[source])["members"][1]
    assert member["detail"] == "夹道" and "anchor" not in member
    town.room_info["dialogue_epoch"] = "restored"
    assert not atlas.project(town, 2, point)["members"][1]["detail"]


def test_unvisited_rooms_hidden_ancestry_and_spectators(town):
    town.narrative.update(party_split=False, party_locations={})
    town.room_info["members"].append({"user_id": 9, "role": "OWNER"})
    assert atlas.project(town, 9, {}) is None
    assert "room" not in _places(atlas.project(town, 1, {}))
    town.narrative.update(party_split=True, party_locations={"沈知还": "street", "5": "room"})
    assert atlas.project(town, 2, {}) is None
    town.node("room").parent = "hideout"
    view = atlas.project(town, 1, {})
    assert "room" not in _places(view)
    assert [m["id"] for m in view["members"]] == ["1"]
    assert atlas.project(town, 5, {}) is None
    town.node("room").parent = "hotel"
    town.node("hotel").parent = "room"
    assert "room" not in _places(atlas.project(town, 1, {}))


def test_no_rooms_claimed_when_the_entrance_is_ambiguous(town):
    town.bundle.edges.append(_road("room", "street"))
    assert not _places(atlas.project(town, 5, {}))["room"]["parent"]


def test_visible_markers_are_centered_and_scoped(town):
    cfg = _map(marker_types=[{"id": "private", "visibility": "kp"}], markers=[
        dict(poi_id="hotel", x=650, y=510, w=100, h=60),
        dict(type="private", label="邮局", x=50, y=70, w=10, h=10),
        dict(visibility="kp_only", label="《公报》报社", x=100, y=100, w=10, h=10),
        dict(poi_id="hideout", label="邮局", x=0, y=0, w=10, h=10),
    ])
    town.scenario["map_config"] = {"street": cfg, "hotel": _map()}
    view = atlas.project(town, 1, {})
    places = _places(view)
    assert places["hotel"]["area_id"] == "street"
    assert (places["hotel"]["x"], places["hotel"]["y"]) == (200, 140)
    assert "x" not in places["post"] and "x" not in places["press"]
    assert "hideout" not in str(view)
    town.scenario["map_config"]["hotel"]["background_url"] = "/hotel.jpg"
    inside = atlas.project(town, 5, {})
    assert inside["area_id"] == "hotel" and inside["overview_id"] == "street"
    assert _places(inside)["hotel"]["overview"] == {"area_id": "street", "x": 200, "y": 140}


def test_calibrated_poi_only_when_visited(town):
    town.node("hotel").extra = {"node_role": "map", "map": {"scene_id": "hotel"}}
    town.node("room").extra = {"node_role": "poi", "poi": {
        "area_id": "hotel", "geometry": {"rect_cells": {"x": -3, "y": 1, "w": 2, "h": 3}}
    }}
    town.scenario["map_config"] = {"hotel": _map(cell_px=50, offset_x=7, offset_y=9)}
    outer = atlas.project(town, 1, {})
    assert "room" not in _places(outer)
    assert outer["members"][-1] == dict(id="5", name="Edward", location="hotel", detail="")
    inside = atlas.project(town, 5, {})
    room = _places(inside)["room"]
    assert (room["area_id"], room["x"], room["y"]) == ("hotel", -93, 134)
    town.scenario["map_config"]["hotel"]["cell_px"] = 0
    assert "x" not in _places(atlas.project(town, 5, {}))["room"]


def test_art_must_match_and_never_read_another_scenario(town, tmp_path, monkeypatch):
    directory = tmp_path/"module"
    path = directory/"assets"/"a13.jpg"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"fixture")
    monkeypatch.setitem(atlas._CALIBRATION, hashlib.sha256(path.read_bytes()).hexdigest(), {"雪中的主街": (798, 660)})
    cfg = {"width": 1536, "height": 1024, "background_url": "/assets/scenarios/module/assets/a13.jpg"}
    town.scenario["map_config"] = {"street": cfg}
    def street():
        return _places(atlas.project(town, 1, {}, scenario_dir=directory))["street"]
    assert (street()["x"], street()["y"]) == (30, 148)
    cfg["background_url"] = "/assets/scenarios/other/assets/a13.jpg"
    assert "x" not in street()
    cfg["background_url"] = "assets/a13.jpg"
    path.write_bytes(b"new artwork")
    assert "x" not in street()
    path.unlink()
    (tmp_path/"other.jpg").write_bytes(b"fixture")
    path.symlink_to(tmp_path/"other.jpg")
    assert "x" not in street()


def test_single_town_map_can_locate_a_site_without_its_own_floorplan(town):
    town.scenario["map_config"] = {"street": _map(markers=[
        dict(location_id="hotel", x=120, y=105, w=60, h=30),
        dict(label="邮局", x="invalid", y=15, w=20, h=20),
    ])}
    view = atlas.project(town, 5, {})
    places = _places(view)
    assert view["area_id"] == view["overview_id"] == places["room"]["area_id"] == "street"
    assert places["hotel"]["x"] == -350 and places["hotel"]["y"] == -280
    assert "x" not in places["post"]
    assert places["room"]["parent"] == "hotel"


def test_previous_chapter_and_remote_gated_area_are_not_shared(town):
    town.bundle.nodes.append(_site("prologue", "一封急电"))
    town.bundle.edges.append(NarrativeEdge(id="intro", from_id="prologue", to_id="street", type="next"))
    town.narrative.update(visit_log=["prologue", "restricted"])
    town.narrative["party_locations"]["5"] = "restricted"
    view = atlas.project(town, 1, {})
    assert "prologue" not in _places(view) and "restricted" not in _places(view)
    assert "Edward" not in str(view)


def test_scene_title_does_not_include_story_outcome_or_other_map_metadata(town):
    town.node("post").title = "邮局：柜台下的金钥匙"
    town.scenario["map_config"] = {
        "street": _map(markers=[dict(label="邮局", x=5, y=12, w=10, h=10, description="秘密暗号")]),
        "gm": _map(markers=[dict(location_id="hotel", x=10, y=30, w=10, h=10)]),
    }
    view = atlas.project(town, 1, {})
    assert _places(view)["post"]["action"] == "去邮局"
    assert "x" not in _places(view)["hotel"]
    assert all(s not in json.dumps(view, ensure_ascii=False)
               for s in ("柜台下", "秘密暗号", "地下实验室", "town.jpg"))
