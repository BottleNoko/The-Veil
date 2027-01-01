"""End-to-end keeper movement with synthetic rooms only."""
from unittest.mock import patch
import pytest

from test_human_kp_p1 import game
from test_chat_turn_pipeline import _login
from test_investigation_atlas import plugin
from trpg_server import room_kp
from trpg_server.agents.narrative.runtime import NarrativeRuntime

URL = "/api/plugins/veil-atlas/rooms/r-1"


@pytest.fixture
def table(game):
    if plugin.bp.name not in game.app.blueprints:
        game.app.register_blueprint(plugin.bp)
    game.graph()
    game.call(3, "kp/claim", {})

    def api(uid=3, body=None, status=200, other=None):
        _login(game.client, uid, f"user{uid}", "USER")
        headers = {"X-Atlas-User":str(other or uid), "X-CSRF-Token":"csrf"}
        r = game.client.open(URL, headers=headers, method="GET" if body is None else "POST", json=body)
        assert r.status_code == status, (r.status_code,r.get_json(silent=True))
        assert "no-store" in r.headers["Cache-Control"]
        return r.json.get("data")
    game.api = api
    return game


def order(board, users=("2","4"), dest="room_cellar", team=False):
    return dict(action="move", revision=board["moveRevision"], target=dest, team=team, users=list(users))


def test_batch_and_regroup(table):
    api = table.api
    board = api()
    ids = {p["id"] for p in board["members"]}
    assert ids == {"1","2","4"}
    assert "moveRevision" not in api(2)
    assert api(4)["location"] == "room_hall"
    command = order(board)
    with patch.object(room_kp,"emit",wraps=room_kp.emit) as emit, patch.object(
            NarrativeRuntime,"record",autospec=True,side_effect=NarrativeRuntime.record) as writes:
        assert api(3, command)["moved"] == 2
        assert writes.call_count == 1
        events = [c for c in emit.call_args_list if c.args[1]=="atlas_updated"]
        assert len(events) == 1 and not events[0].kwargs and set(map(str,events[0].args[2])) == ids | {"3"}
    api(3,command,409)
    assert api(4)["location"] == api(2)["location"] == "room_cellar"
    assert api(1)["location"] == api()["location"] == "room_hall"
    assert table.book(3)["world"]["party_locations"]["2"] == "room_cellar"
    assert api(3,order(api(),ids,"room_cellar",True))["moved"] == 3
    assert all(api(u)["location"]=="room_cellar" for u in (1,2,3,4))
    assert api(3,order(api(),["4"],"room_hall"))["moved"] == 1
    assert api(4)["location"] == "room_hall" and api(1)["location"] == "room_cellar"
    with patch.object(room_kp,"emit",wraps=room_kp.emit) as emit:
        table.book(3,dict(action="move",id="room_hall"))
        assert any(c.args[1]=="atlas_updated" for c in emit.call_args_list)
    assert api(2)["location"]=="room_hall"


def test_refuse_forbidden_and_invalid(table):
    api = table.api
    command = order(api())
    api(2,command,403)
    api(3,command,403,other=2)
    for diff in (dict(users=[]), dict(users=["2","2"]), dict(users=["2","3"]),
                 dict(users=["2","999"]),dict(users=[{}]),dict(team=True),dict(team="true"),
                 dict(target="npc_butler"),dict(target="made_up")):
        api(3,command|diff,400)
    api(3,command|dict(revision="stale"),409)
    assert api(2)["location"]==api(4)["location"]=="room_hall"
    table.call(3,"kp/release-to-ai",{})
    api(3,command,403)
    assert "moveRevision" not in api(3)


def test_stale_roster_and_archive(table):
    api = table.api
    command = order(api())
    members = table.read()["members"]
    next(m for m in members if str(m["user_id"])=="4")["is_spectator"]=True
    table.write(members=members)
    api(3,command,409)
    assert "4" not in {m["id"] for m in api()["members"]}
    api(3,order(api()),400)
    table.write(archived=True)
    api(3,command,403)

@pytest.mark.parametrize("legacy",[False, True])
def test_initial_split_and_paused(table,legacy):
    import json
    from test_narrative_runtime import _bundle
    from trpg_server.agents.narrative.store import save_bundle
    from trpg_server.agents.narrative.state_store import save_narrative_state
    folder=table.tmp_path/"scenarios"/"sample"
    folder.mkdir()
    places=[dict(id=k,title=v,module_type="scene",visibility="public") for k,v in [
        ("room_hall","门厅"),("room_cellar","地下室")]]
    (folder/"scenario.json").write_text(json.dumps(dict(id="sample",modules=places)))
    members=table.read()["members"]
    next(m for m in members if str(m["user_id"])=="4")["character_card_paused"]=True
    table.write(scenario_id="sample",members=members)
    if not legacy:
        bundle=_bundle()
        bundle.start["location_id"]="room_hall"
        save_bundle(folder,bundle)
    save_narrative_state(table.directory,dict(location="room_hall") if legacy else {})
    api=table.api
    board=api()
    assert {p["id"]:p["location"] for p in board["members"]}=={"1":"room_hall","2":"room_hall"}
    api(3,order(board,["2"]))
    assert api(1)["location"]==api()["location"]=="room_hall"
    assert api(2)["location"]=="room_cellar"
    assert "moveRevision" not in api(4)
    api(3,order(api(),["1"]))
    assert api(1)["location"]==api(2)["location"]=="room_cellar"
    assert api()["location"]=="room_hall"
    api(3,order(api(),["1","2"],team=True))
    assert api(1)["location"]==api(2)["location"]==api()["location"]=="room_cellar"


def test_reclaim_invalidates_old_selection(table):
    command=order(table.api())
    table.call(3,"kp/release-to-ai",{})
    table.call(3,"kp/claim",{})
    table.api(3, command, 409)
    assert table.api(2)["location"]=="room_hall"
