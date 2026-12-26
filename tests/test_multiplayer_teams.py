"""Explicit teams change action collection, never room visibility or party position."""
from types import SimpleNamespace

import pytest

from test_chat_turn_pipeline import _login
from test_kp_reply_quotes import room, say, ask
from test_multiplayer_pace import BASE, begin, mark, poll, status
from trpg_server import room_rules
from trpg_server.agents.room_state import save_room_state
from trpg_server.security import USER_ROOM_MEMBERSHIP_KEY


def choose(client, action, name=None, code=200, **extra):
    result = client.put(BASE + "/team", json=dict(action=action, name=name, **extra))
    assert result.status_code == code, result.json
    return (result.json.get("data") or {}).get("name")


@pytest.fixture
def group(room):
    app = room.a.application
    players = [room.a, room.b]
    info = room_rules.load_room_info(room.directory)
    for uid in (3, 4, 5):
        info["members"].append(dict(user_id=uid, username=f"user{uid}", avatar="", role="USER",
                                    is_active=True, room_role="member", status="active",
                                    character_card={"id": f"c{uid}", "name": f"队员{uid}"} if uid != 5 else {}))
        app.config["ACTIVE_SOCKET_SESSIONS"][str(uid)] = True
        app.config[USER_ROOM_MEMBERSHIP_KEY][str(uid)] = {"r-1"}
        c = app.test_client()
        _login(c, uid, f"user{uid}", "USER")
        c.environ_base["HTTP_X_CSRF_TOKEN"] = "csrf"
        players.append(c)
    room_rules.save_room_info(room.directory, info)
    a, b, c, d, watcher = players
    choose(b, "create", "寻灯")
    choose(a, "join", "寻灯")
    choose(c, "create", "松林")
    choose(d, "join", "松林")
    return SimpleNamespace(a=a, b=b, c=c, d=d, watcher=watcher, directory=room.directory)


def test_two_teams_same_room_independent_clock_and_public_messages(group):
    g = group
    begin(g, opening=True)
    red, blue = status(g.a), status(g.d)
    assert red["team"] == "寻灯" and blue["team"] == "松林" and blue["id"] != red["id"]
    assert len(red["members"]) == len(blue["members"]) == 2
    mark(g.c, red["id"], "ready", 409)
    mark(g.b, red["id"], "extend")
    assert not status(g.c)["extended"]
    a = say(g.a, "我检查信封", collect=True, team_name="松林")
    c = say(g.c, "我检查信封", collect=True)
    assert a["metadata"]["team_name"] == "寻灯"
    assert c["joint_window"]["id"] != a["joint_window"]["id"]
    choose(g.a, "join", "松林", 409)
    b = say(g.b, "我问邮差", collect=True)
    group_ids = [m["id"] for m in poll(g.a, a)["actions"]]
    assert group_ids == [a["id"], b["id"]]
    assert poll(g.c, c, advance=True)["ms"] > 0
    ask(g.a, "原话", [], "ai-first-team", joint_ids=group_ids, publish_reply=True)
    assert status(g.d)["id"] == blue["id"]
    public = g.d.get(BASE + "/messages").json["data"]
    assert public[-1]["metadata"]["team_name"] == "寻灯"
    assert [x["id"] for x in public[-1]["metadata"]["reply_quotes"]] == group_ids
    assert [x["id"] for x in g.watcher.get(BASE + "/messages").json["data"]] == [x["id"] for x in public]
    mark(g.d, blue["id"], "ready")
    assert [m["uid"] for m in poll(g.c, c)["actions"]] == ["3"]


def test_legacy_move_and_scene_separation(group):
    g = group
    first = say(g.a, "我去邮局", collect=True)
    second = say(g.c, "我去邮局", collect=True)
    assert first["joint_window"]["id"] != second["joint_window"]["id"]
    say(g.b, "我也去", collect=True)
    assert [a["uid"] for a in poll(g.a, first)["actions"]] == ["1", "2"]
    assert poll(g.c, second)["ms"] > 0
    poll(g.c, second, advance=True)
    save_room_state(g.directory, {"narrative": {"party_split": True,
                    "party_locations": {"1": "inn", "2": "shop", "3": "shop", "4": "shop"}}})
    begin(g, opening=True)
    assert not status(g.a)["active"] and not status(g.b)["active"]
    assert status(g.c)["active"]
    assert "joint_window" not in say(g.b, "我去邮局", collect=True)


def test_change_during_reading_and_return(group):
    g = group
    begin(g, opening=True)
    blue = status(g.c)["id"]
    choose(g.b, "join", "松林")
    assert not status(g.a)["active"]
    assert status(g.b)["id"] == blue and len(status(g.d)["members"]) == 3
    assert choose(g.b, "solo") == "单独行动"
    assert "joint_window" not in say(g.b, "去码头", collect=True)
    assert not status(g.b)["active"] and len(status(g.d)["members"]) == 2
    choose(g.a, "leave")
    choose(g.b, "leave")
    choose(g.b, "join", "寻灯", 400)
    begin(g)
    assert status(g.b)["team"] == "默认队"


def test_self_only_and_stale_chat_write(group):
    g = group
    stale = room_rules.load_room_info(g.directory)
    choose(g.watcher, "join", "松林", 403)
    choose(g.c, "join", "寻灯", 400, user_id=2)
    choose(g.a, "create", "松林", 400)
    choose(g.b, "create", "<script>", 400)
    choose(g.b, "create", "A" * 13, 400)
    choose(g.b, "create", "默认队", 400)
    choose(g.a, "join", "松林")
    room_rules.save_room_info(g.directory, stale)
    members = g.b.get(BASE + "?message_limit=0").json["data"]["members"]
    assert [m.get("team_name") for m in members[:4]] == ["松林", "寻灯", "松林", "松林"]
    info = room_rules.load_room_info(g.directory)
    info["members"][0].update(status="removed", is_active=False)
    room_rules.save_room_info(g.directory, info)
    assert "team_name" not in room_rules.load_room_info(g.directory)["members"][0]


def test_different_investigations_merge_even_before_opening(group):
    g = group
    first = say(g.a, "我问管家，昨晚有客人吗？", collect=True)
    second = say(g.b, "我检查抽屉里的东西", collect=True)
    assert first["joint_window"]["id"] == second["joint_window"]["id"]
    assert [m["id"] for m in poll(g.b, second)["actions"]] == [first["id"], second["id"]]
