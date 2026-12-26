"""Room-aware, private overlays on top of the same shared tabletop."""
import json
from pathlib import Path

import pytest
from flask import Flask

from test_map_locations import town
from test_veil_map_plugin import _login, _map, _write_room, veil_map
from trpg_server.agents.narrative.state_store import save_narrative_state
from trpg_server.agents.narrative.store import save_bundle

URL = "/api/plugins/veil-map/rooms/room1/map"


def store(file, obj):
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(obj, ensure_ascii=False))


@pytest.fixture
def party(tmp_path, town):
    rd = _write_room(tmp_path)/"room1"
    info = json.loads((rd/"info.json").read_text())
    info.update(town.room_info, creator_id=1, scenario_version="1.0.0", ruleset_id="coc7")
    for member in info["members"]:
        member.update(status="active", is_active=True)
    store(rd/"info.json", info)
    folder = tmp_path/"scenarios/module"
    scenario = {"id": "module", "title": "雪夜", "scenario_version": "1.0.0", "modules": [
        {"id": n.id, "title": n.title} for n in town.bundle.location_nodes],
        "map_config": {k: {"background_url": "/assets/test/"+k+".jpg", "width": 1400, "height": 960}
                       for k in ["street", "hotel", "room"]}}
    store(folder/"scenario.json", scenario)
    store(folder/"versions/1.0.0.json", scenario)
    save_bundle(folder, town.bundle)
    save_narrative_state(rd,town.narrative)
    point={"epoch":None, "scenario":"module", "people":[{"name":"马丁","place":"street","sex":"男"}],
           "details":{"沈知还":["street","夹道"],"2":["street","夹道"]}}
    store(tmp_path/"history/room-room1-kp.json",
          [{"role":"assistant", "content":"夹道口传来脚步声，报社后窗的灯还亮着。", "dialogue_state":point}])
    app=Flask(__name__)
    app.secret_key="local"
    app.config.update(ROOMS_DIR=rd.parent, CONFIG_DIR=tmp_path/"config",
                      SCENARIOS_DIR=folder.parent, HISTORY_DIR=tmp_path/"history")
    app.register_blueprint(veil_map.bp)
    return app.test_client(),rd


def test_each_investigator_follows_own_board_and_contacts(party):
    client,rd=party
    def contents():
        return {p:p.read_bytes() for p in rd.parent.parent.rglob("*.json")}
    before=contents()
    for uid,where in [(1,"street"), (5,"room"), (2,"street"), (5,"room")]:
        _login(client,uid)
        response=client.get(URL)
        assert response.status_code==200 and "no-store" in response.headers["Cache-Control"]
        data=response.json["data"]
        assert data["map"]["background"]=="/assets/test/"+where+".jpg"
        journey=data["journey"]
        assert journey["self"]==str(uid) and journey["read_only"]
        assert journey["location"]==where and journey["area_id"]==where
        assert not data["scene_binding"]["managed"]
        text=json.dumps(data,ensure_ascii=False)
        assert not any(v in text for v in ["山顶民宅","地下实验室","另有一条密道","sightings","dialogue_state"])
        if where=="room":
            assert not journey["npcs"] and "马丁" not in text and "夹道" not in text
        else:
            assert [n["name"] for n in journey["npcs"]]==["马丁"]
            assert journey["npcs"][0]["anchor"]=="press"
        assert client.post(URL+"/sync-scene",json={}).json["data"]["changed"] is False
    assert before==contents()


def test_checkpoint_expiry_and_combat(party):
    client,rd=party
    _login(client,1)
    info=json.loads((rd/"info.json").read_text())
    store(rd/"info.json",{**info,"dialogue_epoch":"restored"})
    assert not _map(client)["journey"]["npcs"]
    state=json.loads((rd/"state.json").read_text())
    store(rd/"state.json",{**state,"combat":{"active":True}})
    assert "journey" not in _map(client)


def test_hidden_tabletop_token_is_not_restored_by_overlay():
    state={"tokens":[{"name":"马丁","kind":"npc"}],"fog":{"enabled":True}}
    view={"tokens":[], "grid_size":64}
    journey={"self":"1","members":[{"id":"1","location":"street","anchor":"press","detail":"报社后夹道"}],
             "places":[{"id":"street","parent":"press","overview":{"x":16,"y":32}},{"id":"press","x":32,"y":32}],
             "npcs":[{"name":"马丁","location":"street"}],"location":"street","area_id":"street"}
    veil_map._mask_journey(journey,state,view,set())
    assert not journey["npcs"] and len(journey["places"])==1
    assert "press" not in str(journey) and "报社" not in str(journey) and "overview" not in str(journey)


def test_archived_observations_never_served_to_players(tmp_path):
    from test_room_console_archive import _app, _login as archive_login
    client=_app(tmp_path).test_client()
    archive_login(client)
    filename=tmp_path/"room-archives/old.json"
    row={"role":"assistant","content":"广场","dialogue_state":{"sightings":{"5":"仅自己可见"}}}
    store(filename,{"id":"old","ai_history":[row]})
    resp=client.get("/api/room-archives/old")
    assert resp.status_code==200 and resp.json["data"]["ai_history"]==[{"role":"assistant","content":"广场"}]
    assert json.loads(filename.read_text())["ai_history"]==[row]
