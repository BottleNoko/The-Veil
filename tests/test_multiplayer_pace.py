"""Room timing with an in-process clock, real Flask routes and a stub KP."""
import json
import pytest

from test_chat_turn_pipeline import _login
from test_kp_reply_quotes import room, say, ask, save
from trpg_server import room_rules
from trpg_server.agents.room_state import save_room_state
from trpg_server.room_ops import joint_turns, reading
from trpg_server.security import USER_ROOM_MEMBERSHIP_KEY

BASE = "/api/rooms/r-1"
READ = BASE + "/reading"


def status(client):
    response = client.get(READ)
    assert response.status_code == 200, response.json
    return response.json["data"]


def mark(client, token, action, code=200):
    response = client.post(READ, json={"id": token, "action": action})
    assert response.status_code == code, response.json
    return response.json.get("data")


def poll(client, message, advance=False, code=200):
    route = f"{BASE}/joint-turns/{message['joint_window']['id']}/{message['id']}"
    result = client.post(route, json={"advance": advance})
    assert result.status_code == code, result.json
    return result.json.get("data")


def begin(room, **flags):
    info = room_rules.load_room_info(room.directory)
    with room.a.application.app_context():
        joint_turns.begin_reading(room.directory, info, 1, "木门打开了。", **flags)


@pytest.mark.parametrize(("text", "opts", "secs"), [
    ("门锁着。", {}, 5), ("店主说：“他没来过。”", {}, 15),
    ("调查员抵达了邮局。", {}, 30), ("邮戳", {"discovery": True}, 30),
    ("信" * 365, {}, 45), ("开场", {"opening": True}, 45), ("长篇", {"opening": True, "relaxed": True}, 90),
])
def test_duration(text, opts, secs):
    assert reading.duration(text, **opts) == secs


def test_published_reply_both_clients_ready_one_combined_kp_turn(room, monkeypatch):
    monkeypatch.setattr(joint_turns, "monotonic", lambda: 100.)
    start = say(room.a, "门后有什么？")
    ask(room.a, start["content"], [start["id"]], publish_reply=True)
    state = status(room.b)
    assert state["ms"] == 5000
    token = state["id"]
    assert status(room.a)["id"] == token
    assert [m["name"] for m in state["members"]] == ["韩川", "沈知还"]
    normal = say(room.b, "等我看完", collect=True, chat_target="players")
    assert "joint_window" not in normal
    assert "joint_window" not in say(room.b, "/check 侦查", collect=True)
    assert not status(room.b)["ready"]
    first = say(room.a, "我检查尸体", collect=True)
    assert first["joint_window"]["reading"]
    assert status(room.a)["submitted"] and status(room.a)["ready"]
    assert poll(room.a, first, advance=True)["ms"] == 5000
    assert room.a.post("/api/chat", json=dict(room_id="r-1", content="先偷偷推进",
                                             source_ids=[first["id"]])).status_code == 409
    assert len(room.calls) == 1
    mark(room.b, token, "extend")
    assert mark(room.b, token, "extend")["ms"] == 20000
    assert poll(room.a, first)["ms"] == 20000
    other = say(room.b, "我问管家今天谁来过", collect=True)
    assert not status(room.a)["active"]
    poll(room.b, first, code=404)
    assert poll(room.b, other)["actions"][0]["uid"] == "1"
    ids = [item["id"] for item in poll(room.b, other)["actions"]]
    assert ids == [first["id"], other["id"]]
    assert poll(room.a, first)["actions"] == []
    ask(room.b, "客户端伪造", [], "ai-2", joint_ids=ids, publish_reply=True)
    assert len(room.calls) == 2
    reply = room.b.get(BASE + "/messages").json["data"][-1]
    assert [q["id"] for q in reply["metadata"]["reply_quotes"]] == ids
    assert status(room.a)["id"] != token
    mark(room.b, token, "ready", 409)
    assert not status(room.b)["ready"]


def test_fallback_once_and_no_artificial_turn_or_replay(room):
    save(room.a, "伪造的 KP 发言")
    assert not status(room.a)["active"]
    source = say(room.a, "窗外有什么")
    answer = ask(room.a, source["content"], [source["id"]], scenario_start=True)
    assert not status(room.a)["active"]
    save(room.a, answer)
    assert 44000 <= status(room.a)["ms"] <= 45000
    token = status(room.a)["id"]
    mark(room.a, token, "ready")
    assert not mark(room.b, token, "ready")["active"]
    assert len(room.calls) == 1
    save(room.a, answer)
    assert not status(room.b)["active"]


def test_timeout_and_disconnect_release_waiting_action(room, monkeypatch):
    now = [100.]
    monkeypatch.setattr(joint_turns, "monotonic", lambda: now[0])
    begin(room, opening=True)
    msg = say(room.a, "我推门", collect=True)
    assert poll(room.a, msg)["ms"] == 45000
    now[0] += 45
    assert poll(room.a, msg)["actions"][0]["content"] == "我推门"
    begin(room)
    again = say(room.b, "我问店主", collect=True)
    room.a.application.config[USER_ROOM_MEMBERSHIP_KEY]["1"].clear()
    assert poll(room.b, again)["ms"] == 0
    begin(room)
    assert not status(room.b)["active"]
    assert "joint_window" not in say(room.b, "我推门", collect=True)


def test_owner_controls_and_off_keeps_legacy_travel(room, monkeypatch):
    monkeypatch.setattr(joint_turns, "monotonic", lambda: 200.)
    url = BASE + "/house-rules"
    def configure(client, mode):
        return client.put(url, json={"house_rules": {"multiplayer_pace": mode}})
    assert configure(room.b, "off").status_code == 403
    assert configure(room.a, "bad").status_code == 400
    assert configure(room.a, "relaxed").status_code == 200
    begin(room)
    assert status(room.a)["ms"] == 10000
    msg = say(room.b, "我问店主", collect=True)
    assert configure(room.a, "off").status_code == 200
    assert poll(room.b, msg)["ms"] == 0
    begin(room)
    assert not status(room.a)["active"]
    assert "joint_window" not in say(room.a, "我问店主", collect=True)
    assert say(room.a, "我去仓库", collect=True)["joint_window"]["ms"] == 8000


@pytest.mark.parametrize("interior", [True, False])
def test_split_and_subrooms_isolate_voters_and_actions(room, interior):
    app = room.a.application
    info = room_rules.load_room_info(room.directory)
    for i in range(3, 9):
        info["members"].append(dict(user_id=i, username=f"user{i}", avatar="", is_active=True,
                                    character_card={"name": f"探员{i}"} if i != 5 else {},
                                    is_ai_player=i == 6, control_mode="ai" if i == 7 else "human",
                                    room_role="spectator" if i == 8 else "member"))
        app.config["ACTIVE_SOCKET_SESSIONS"][str(i)] = True
        app.config[USER_ROOM_MEMBERSHIP_KEY][str(i)] = {"r-1"}
    room_rules.save_room_info(room.directory, info)
    locations = {str(i): "inn" if interior or i <= 2 else "port" for i in range(1, 9)}
    save_room_state(room.directory, {"narrative": {"location": "inn", "party_split": True,
                                                    "party_locations": locations}})
    if interior:
        history = app.config["HISTORY_DIR"] / "room-r-1-kp.json"
        history.parent.mkdir(exist_ok=True)
        history.write_text(json.dumps([dict(role="assistant", dialogue_state={
            "scenario": "", "details": {"3": ["inn", "书房"], "4": ["inn", "书房"]}})]))
    def player(i):
        c = app.test_client()
        _login(c, i, f"user{i}", "USER")
        c.environ_base["HTTP_X_CSRF_TOKEN"] = "csrf"
        return c
    c, d, spectator = player(3), player(4), player(5)
    begin(room)
    assert not status(c)["active"]
    begin(room, opening=True)
    a_id = status(room.a)["id"]
    c_id = status(c)["id"]
    assert a_id != c_id and len(status(room.a)["members"]) == len(status(c)["members"]) == 2
    assert not status(spectator)["active"]
    mark(c, a_id, "extend", 409)
    mark(spectator, a_id, "ready", 409)
    msg = say(c, "我搜查抽屉", collect=True)
    mark(d, c_id, "ready")
    assert poll(c, msg)["ms"] == 0
    assert status(room.a)["active"]
    assert not any(m["ready"] for m in status(room.a)["members"])


@pytest.mark.parametrize("moved", [False, True])
def test_settlement_respects_solo_and_last_minute_split(room, moved):
    begin(room, opening=True)
    a = say(room.a, "我去邮局" if moved else "我独自去邮局", collect=True)
    b = say(room.b, "我跟随韩川", collect=True)
    if moved:
        save_room_state(room.directory, {"narrative": {"party_split": True,
                        "party_locations": {"1": "inn", "2": "port"}}})
    assert [x["id"] for x in poll(room.a, a)["actions"]] == [a["id"]]
    assert [x["id"] for x in poll(room.b, b)["actions"]] == [b["id"]]


def test_rewind_and_combat_skip_wait(room):
    begin(room)
    msg = say(room.a, "我搜查", collect=True)
    info = room_rules.load_room_info(room.directory)
    info["dialogue_epoch"] = "rewind"
    room_rules.save_room_info(room.directory, info)
    poll(room.a, msg, code=404)
    assert not status(room.b)["active"]
    save_room_state(room.directory, {"combat": {"active": True}})
    begin(room)
    assert not status(room.a)["active"]
