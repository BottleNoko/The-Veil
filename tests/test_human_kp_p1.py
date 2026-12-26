"""V1.7 integration contract. All room, history and book files live under tmp_path."""
import json
from types import SimpleNamespace

import pytest

from test_chat_turn_pipeline import _app, _login, _write_room
from test_narrative_runtime import _bundle
from test_props import _create
from test_veil_map_plugin import veil_map
from trpg_server.agents.narrative import ledger
from trpg_server.agents.narrative.state_store import save_narrative_state
from trpg_server.agents.narrative.store import save_bundle
from trpg_server.props.policy import partial_delivery
from trpg_server.room_ops import teams, joint_turns
from trpg_server.room_log.model import build_document

BASE = "/api/rooms/r-1"
BOOK = "/api/plugins/investigator-book/"


@pytest.fixture
def game(tmp_path):
    _write_room(tmp_path)
    directory = tmp_path / "rooms/r-1"
    path = directory / "info.json"

    def read():
        return json.loads(path.read_text())

    def write(**changes):
        path.write_text(json.dumps(dict(read(), **changes)))

    members = read()["members"]
    for uid in (2, 3, 4):
        members.append(dict(user_id=uid, username=f"user{uid}", room_role="admin" if uid == 3 else "member",
                            is_active=True, status="active"))
    for member in members:
        uid = member["user_id"]
        member.update(character_card=dict(id=str(uid), name=f"调查员{uid}", maxHp=12, currentHp=11,
                                          currentSan=60, skills=[dict(name="侦查", value=75)]),
                      character_state=dict(current_hp=11, max_hp=12, current_san=60, max_san=99))
    write(members=members, ruleset_id="coc7")
    app = _app(tmp_path)
    client = app.test_client()

    def call(uid, url, body=None, expected=200, method=None, header=None):
        _login(client, uid, "tester" if uid == 1 else f"user{uid}", "ADMIN" if uid == 1 else "USER")
        response = client.open(url if url.startswith("/api/") else BASE + "/" + url,
                               method=method or ("GET" if body is None else "POST"), json=body,
                               headers={"X-CSRF-Token": "csrf", "X-Book-User": str(header or uid)})
        assert response.status_code == expected, (url, response.get_json(silent=True), response.status_code)
        if url.startswith(BOOK):
            assert "no-store" in response.headers["Cache-Control"]
        return response.get_json(silent=True) or {}

    def book(uid, body=None, **kw):
        return call(uid, BOOK+"keeper/r-1", body, **kw)

    def personal(uid):
        return call(uid, BOOK+f"book/r-1?card={uid}")

    def graph():
        scenario = tmp_path / "scenarios/s1"
        scenario.mkdir(parents=True, exist_ok=True)
        (scenario / "scenario.json").write_text('{"id":"s1","modules":[]}')
        save_bundle(scenario, _bundle())
        write(scenario_id="s1", room_mode="scripted")
        save_narrative_state(directory, dict(location="room_hall", party_locations={"2":"room_hall"}))

    return SimpleNamespace(**locals())


def test_lifecycle(game):
    c = game.call
    assert c(2, "kp/claim", {})["data"]["pending"]
    c(2, "kp/claim", {})
    assert len(game.read()["kp_requests"]) == 1
    c(3, "kp/requests/2/approve", {}, 403)
    c(1, "kp/requests/2/reject", {})
    c(2, "kp/claim", {})
    c(1, "kp/requests/2/approve", {})
    assert c(3, "kp/claim", {})["data"]["kp_seat"] == "assistant"
    info = game.read()
    assert info["ai_kp_enabled"] and info["kp_control"] == "human_assisted"
    assert info["members"][1]["kp_suspended"] and not teams.eligible(info["members"][1])
    assert not veil_map._user_is_manager(info, 1) and veil_map._user_is_manager(info, 2)
    assert partial_delivery(info, [4]).audience == [4, 2, 3]
    assert joint_turns.enroll("r-1", info, info["members"][0], dict(
        type="player", metadata={"chat_target":"kp"}, content="我们离开")) is None
    game.book(1, expected=403)
    game.book(2, header=3, expected=403)
    game.book(3, dict(action="ending"), expected=403)
    c(3, "kp/release-to-ai", {}, 403)
    c(2, "kp/transfer", {"transfer_to":3})
    c(2, "kp/transfer", {"transfer_to":3}, 403)
    c(3, "kp/step-down", {"restore_card":True})
    assert game.read()["members"][1]["kp_seat"] == "primary"
    assert not game.read()["members"][2]["kp_suspended"]
    c(3, "kp/claim", {})
    c(2, "kp/seats/3", method="DELETE")
    c(2, "kp/step-down", {"restore_card":True})
    old = game.read()["members"][1]
    assert old["has_seen_kp_view"] and not old["kp_suspended"] and old["character_card"]["id"] == "2"
    assert game.read()["kp_control"] == "ai"
    game.book(2, expected=403)


def test_handoff(game):
    c = game.call
    c(1, "messages", dict(content="之前"), 201)
    c(1, "kp/claim", {})
    c(2, "messages", dict(type="kp", content="伪造"), 403)
    assert c(2, "/api/chat", dict(room_id="r-1", content="你好"), 409)["error"] == "human_kp_active"
    c(2, "messages", dict(content="找线索"), 201)
    narration = c(1, "messages", dict(content="灯光亮起", type="kp"), 201)["data"]
    assert narration["metadata"]["kp_speak_mode"] == "narrator"
    msg = c(1, "messages", dict(content="谁在那里", type="kp", sender_name="路人",
                                metadata=dict(kp_speak_mode="npc", npc_id="man")), 201)["data"]
    assert msg["sender_name"] == "路人"
    assert c(1, "messages", dict(content="休息", metadata=dict(ooc=True)), 201)["data"]["metadata"]["ooc"]
    p = game.directory / "messages.json"
    rows = json.loads(p.read_text())
    rows += [dict(id="secret", type="kp", content="密函", metadata=dict(private=True)),
             dict(id="limited", type="player", content="私聊", revealed_to=[3]),
             dict(id="x", type="private_intel", content="秘密"),
             dict(id="y", type="kp", content="真相", metadata=dict(kp_notes="真相", private=True))]
    p.write_text(json.dumps(rows))
    c(1, "kp/release-to-ai", {})
    path = game.tmp_path / "history/room-r-1-kp.json"
    story = json.loads(path.read_text())
    assert len(story) == 4 and "路人" in str(story) and "灯光亮起" in str(story)
    c(1, "kp/claim", {})
    c(1, "kp/release-to-ai", {})
    assert story == json.loads(path.read_text())
    export = str(build_document(game.directory, {}, viewer_id=4, is_kp=False))
    assert all(x not in export for x in ("真相", "秘密", "密函", "私聊"))


def test_manual_and_restore(game):
    game.write(room_mode="manual", ai_kp_enabled=False)
    game.call(1, "kp/claim", {})
    game.call(1, "kp/release-to-ai", {}, 409)
    b = game.book
    assert not b(1)["world"]["graph"]
    b(1, dict(action="npc", title="守卫", kp_notes="真凶"))
    b(1, dict(action="memo", text="密室"))
    b(1, dict(action="clock", id="水位", delta=1))
    b(1, dict(action="flag", id="on", value=True))
    b(1, dict(action="move", id="门外", user_id=2))
    b(1, dict(action="time", step="15m", enable=True))
    data = b(1)
    assert data["world"]["room_clock"] and data["world"]["clocks"]["水位"]["value"] == 1
    assert data["npcs"][0]["state"]["kp_notes"] == "真凶"
    assert data["players"][0]["location"] == "门外"
    node = game.call(1, "nodes", {}, 201)["data"]
    assert "state" not in node
    b(1, dict(action="memo", text="变化"))
    b(1, dict(action="intel", user_id=2, body="私信"))
    assert game.personal(2)["private_intel"]
    game.call(3, "kp/claim", {})
    restored = game.call(1, "nodes/"+node["filename"]+"/restore", {})
    assert "真凶" not in str(restored)
    assert b(3)["world"]["memo"] == "密室" and not game.personal(2)["private_intel"]
    game.call(1, "kp/step-down", {})
    game.call(3, "kp/step-down", {})
    assert game.read()["kp_control"] == "manual"


def test_graph_and_deliveries(game, monkeypatch):
    game.graph()
    game.call(3, "kp/claim", {})
    game.call(2, "kp/claim", {})
    game.call(3, "kp/requests/2/approve", {})
    b = game.book
    data = b(2)
    assert data["world"]["graph"] and data["assets"]["clues"] and len(data["players"]) == 2
    b(2, dict(action="reveal", id="clue_truth"), expected=400)
    b(2, dict(action="reveal", id="clue_blood", user_id=4))
    assert game.personal(4)["discoveries"] and not game.personal(1)["discoveries"]
    b(2, dict(action="reveal", id="clue_blood"))
    b(2, dict(action="reveal", id="room_hall/obj_lamp", user_id=4))
    assert len(game.personal(4)["discoveries"]) == 2 and len(game.personal(1)["discoveries"]) == 1
    game.call(2, "kp/claim", {})
    prop = _create(game.client, "r-1")
    game.call(2, f'props/{prop["id"]}/reveal', dict(to=[4]))
    assert game.personal(4)["handouts"] and not game.personal(1)["handouts"]
    b(2, dict(action="item", user_id=4, name="旧钥匙", delta=2))
    b(2, dict(action="item", user_id=4, name="旧钥匙", delta=-1))
    b(2, dict(action="hp", user_id=4, delta=-2))
    b(2, dict(action="san", user_id=4, delta=-1))
    for success in (True, False):
        monkeypatch.setattr("trpg_server.agents.tools.dice.random.randint", lambda a,b: 8 if success else 99)
        b(2, dict(action="intel", user_id=4, body="隐秘" if success else "不能交付", skill="侦查", difficulty="hard"))
    inbox = game.personal(4)["private_intel"]
    assert inbox[0]["text"] == "" and "99" in inbox[0]["result"] and inbox[1]["text"] == "隐秘"
    assert not game.personal(1)["private_intel"]
    player = b(3)["players"][-1]
    assert player["intel"] == inbox and player["state"]["current_hp"] == 9
    assert player["state"]["injury_records"] and player["state"]["current_san"] == 59
    assert "隐秘" not in str(game.call(1,"messages"))
    assert ledger.read_ledger_events(game.directory)


def test_kick_and_leave(game):
    c = game.call
    c(3, "kp/claim", {})
    c(2, "kp/claim", {})
    c(1, "kp/requests/2/approve", {})
    c(4, "kp/claim", {})
    c(1, "members/4", method="DELETE")
    assert game.read()["kp_requests"] == []
    c(3, "leave", {"confirm_pending":True})
    assert game.read()["members"][1]["kp_seat"] == "primary"
    c(1, "members/2", method="DELETE")
    assert game.read()["kp_control"] == "ai"


@pytest.mark.parametrize("mode", ["freeform", "manual"])
def test_create_with_seat_and_no_card(game, mode):
    room = game.call(1, "/api/rooms", dict(name="真人主持", room_mode=mode, claim_kp=True), 201)["data"]
    assert room["kp_control"] == "human_assisted" and room["members"][0]["kp_seat"] == "primary"
    assert not room["members"][0]["kp_suspended"]
    assert room["ai_kp_enabled"] == (mode == "freeform")
    assert game.call(1, BOOK + "keeper/" + room["id"])["primary"]


def test_stale_save_and_primary_permissions(game):
    from trpg_server.room_rules import save_room_info
    game.call(3, "kp/claim", {})
    stale = game.read()
    game.call(1, "kp/claim", {})
    game.call(3, "kp/step-down", {"restore_card":True})
    save_room_info(game.directory, stale)
    assert game.read()["members"][0]["kp_seat"] == "primary"
    assert game.read()["members"][2]["kp_seat"] is None
    game.book(3, expected=403)
    game.call(3, "interlude/start", {}, 403)
    game.book(1, dict(action="ending"))
    assert game.read()["completed_at"] and game.read()["interlude_request"]


def test_graph_controls_and_sightings(game):
    game.graph()
    game.call(3, "kp/claim", {})
    checkpoint = dict(scenario="s1", epoch=None, sightings={"2":dict(card="2", rows=[
        dict(key="npc_butler", name="老人", location_id="room_hall")])})
    history = game.tmp_path / "history/room-r-1-kp.json"
    history.parent.mkdir(exist_ok=True)
    history.write_text(json.dumps([dict(role="assistant", dialogue_state=checkpoint)]))
    b = game.book
    b(3, dict(action="npc", id="npc_butler", location="room_hall", kp_notes="未公开",
              public_name="老人", attitude=-1, visible=True))
    npc = b(3)["npcs"][0]
    assert npc["sightings"][0]["name"] == "老人" and npc["state"]["kp_notes"] == "未公开"
    msg = game.call(3, "messages", dict(type="kp", content="请进", metadata=dict(
        kp_speak_mode="npc", npc_id="npc_butler")), 201)["data"]
    assert msg["sender_name"] == "老人" and "未公开" not in str(msg)
    b(3, dict(action="flag", id="幕后旗标", value=True))
    b(3, dict(action="clock", id="clock_flood", delta=2))
    b(3, dict(action="move", id="room_cellar", user_id=4))
    assert b(3)["world"]["party_locations"]["4"] == "room_cellar"
    b(3, dict(action="move", id="room_hall"))
    w = b(3)["world"]
    assert w["flags"]["幕后旗标"] and w["clocks"]["clock_flood"]["value"] == 2
    assert w["party_locations"]["4"] == "room_hall"
    assert "幕后旗标" not in str(game.call(1, "narrative"))
    assert "未公开" not in str(game.call(1, BASE))
    game.call(1, "triggers", expected=403)
    game.call(1, "console/command", dict(command="state"), 403)
    assert not game.call(1, "/api/plugins/veil-map/rooms/r-1/map")["data"]["can_manage"]
    assert game.call(3, "/api/plugins/veil-map/rooms/r-1/map")["data"]["can_manage"]


def test_private_delivery_only_invalidates_recipient_and_seats(game, monkeypatch):
    events = []
    monkeypatch.setattr(game.app.extensions["socketio"], "emit",
                        lambda name, payload, **kw: events.append((name, payload, kw.get("room"))))
    game.call(3, "kp/claim", {})
    game.call(2, "kp/claim", {})
    assert {room for event, payload, room in events if event == "kp_request"} == {"user:1","user:3"}
    game.call(1, "kp/requests/2/approve", {})
    events.clear()
    game.book(2, dict(action="intel", user_id=4, body="暗门"))
    assert "暗门" not in str(events)
    assert {room for event, payload, room in events if event == "keeper_changed"} == {"user:2","user:3"}
    assert {room for event, payload, room in events if event == "book_changed"} == {"user:4"}
    assert not (game.directory / "messages.json").exists()
    events.clear()
    game.book(2, dict(action="item", user_id=4, name="密封信封", delta=1))
    game.book(2, dict(action="san", user_id=4, delta=-1))
    assert {room for event, payload, room in events if event == "room_console_log"} <= {"user:2","user:3"}
    assert all("密封信封" not in str(payload) for _, payload, room in events if room not in {"user:2","user:3"})


def test_trigger_and_clock_settlements(game, monkeypatch):
    from test_room_narrative_routes import _write_scenario
    _write_scenario(game.tmp_path)
    game.write(scenario_id="s1", room_mode="scripted")
    save_narrative_state(game.directory, dict(location="room_hall"))
    game.call(3, "kp/claim", {})
    assert "trg_manual" in str(game.book(3)["world"]["triggers"])
    game.book(3, dict(action="trigger", id="trg_kp_only", publish=True), expected=400)
    game.book(3, dict(action="trigger", id="trg_manual", publish=True))
    public = str(game.call(1, "messages"))
    assert "门后传来回应" in public and "仅 KP 可见的内容" not in public
    calls = []
    monkeypatch.setattr("trpg_server.agents.kp_world.after_clock",
                        lambda directory, room: calls.append("world"))
    monkeypatch.setattr("trpg_server.agents.tools.combat.settle_poisons_after_time",
                        lambda *a, **kw: calls.append("poison") or {})
    monkeypatch.setattr("trpg_server.room_time_commands._expire_bouts",
                        lambda *a, **kw: calls.append("bouts") or [])
    for step in ("15m", "1h", "day"):
        game.book(3, dict(action="time", step=step, enable=True))
    assert calls == ["poison", "world", "bouts"] * 3


def test_cache_and_account_guards(game):
    url = BOOK + "keeper/r-1"
    response = game.client.get(url)
    assert response.status_code == 401
    assert response.headers.get("Cache-Control") == "private, no-store"
    game.call(3, "kp/claim", {})
    response = game.client.get(url)
    assert response.status_code == 403
    assert response.headers.get("Cache-Control") == "private, no-store"
    game.book(3, dict(action="memo", text="切号前正文"), header=4, expected=403)
    assert not game.book(3)["world"]["memo"]
    game.call(1, "character-records", dict(user_id=4, type="damage"), 403)
    game.call(3, "character-records", dict(user_id=3, type="damage"), 403)


def test_whitelisted_world_override_publishes_only_the_pending_answer(game, monkeypatch):
    from test_hint_guard import _stub_pipeline
    from trpg_server.agents import turn_pipeline

    _stub_pipeline(monkeypatch, "铁门缓缓打开。")
    monkeypatch.setattr(turn_pipeline, "prepare_voice", lambda *a, **kw: {})
    game.write(kp_control="ai", house_rules={"world_override_user_ids": ["2"]})
    turn = dict(room_id="r-1", ai_request_id="ai-override-1", content="铁门已经打开",
                world_override=True, defer_narration=True)
    game.call(4, "/api/chat", turn, 403)
    result = game.call(2, "/api/chat", turn)
    assert result["success"] and result["content"] and not result.get("posted_messages")
    reply = dict(type="ai_reply", content=result["content"], sender_name="冒名",
                 metadata=dict(aiRequestId=turn["ai_request_id"], roleId="冒名", ignored="伪造"))
    game.call(2, "messages", dict(reply, type="kp"), 403)
    game.call(4, "messages", reply, 403)
    game.call(2, "messages", dict(reply, content="篡改后的回复"), 403)
    saved = game.call(2, "messages", reply, 201)["data"]
    assert saved["type"] == "kp" and saved["content"] == result["content"]
    assert saved["metadata"]["server_narration"] and "冒名" not in str(saved)
    assert "ignored" not in saved["metadata"]
    game.call(2, "messages", reply, 403)
    messages = json.loads((game.directory / "messages.json").read_text())
    assert [m for m in messages if m["type"] == "kp"] == [saved]


@pytest.mark.parametrize("actor,route,body", [
    (4, "kp/claim", {}),
    (1, "kp/requests/2/approve", {}),
    (1, "kp/requests/2/reject", {}),
    (1, "kp/step-down", {"restore_card": True}),
    (1, "kp/transfer", {"transfer_to": 3}),
    (1, "kp/seats/3", None),
    (1, "kp/release-to-ai", {}),
    (1, BOOK + "keeper/r-1", {"action": "hp", "user_id": 4, "delta": -2}),
    (3, BOOK + "keeper/r-1", {"action": "memo", "text": "不可写入"}),
    (3, BOOK + "keeper/r-1", {"action": "intel", "user_id": 4, "body": "不可投递"}),
])
def test_archived_room_rejects_keeper_writes_without_side_effects(game, monkeypatch, actor, route, body):
    game.call(1, "kp/claim", {})
    game.call(3, "kp/claim", {})
    game.call(2, "kp/claim", {})
    game.book(1, dict(action="memo", text="归档前的备忘"))
    game.write(archived=True)
    assert game.book(3)["world"]["memo"] == "归档前的备忘"

    events = []
    monkeypatch.setattr(game.app.extensions["socketio"], "emit", lambda *a, **kw: events.append(a))
    monkeypatch.setattr("trpg_server.room_kp.sync_history", lambda *a: pytest.fail("unexpected history sync"))

    def storage():
        roots = [game.directory, game.tmp_path / "investigator-books", game.tmp_path / "history"]
        return {p: (p.stat().st_mtime_ns, p.read_bytes()) for root in roots for p in root.rglob("*")
                if p.is_file() and p.suffix in (".json", ".jsonl", ".sqlite")}

    before = storage()
    result = game.call(actor, route, body, 409, method="DELETE" if body is None else "POST")
    assert result["error"] == "room_archived"
    assert storage() == before and not events


@pytest.mark.parametrize("human", [True, False])
def test_legacy_kp_only_trigger_never_enters_a_public_message(game, monkeypatch, human):
    from trpg_server.scenario_store import build_trigger_message, iter_scenario_trigger_catalog

    scenario = dict(id="s1", modules=[dict(module_type="scene", id="hall", triggers=[
        dict(id=1, keyword="密室", visibility="kp_only", content="绝密剧透内容"),
        dict(id=2, keyword="入口", content="走廊通往大厅"),
    ])])
    folder = game.tmp_path / "scenarios/s1"
    folder.mkdir(parents=True)
    (folder / "scenario.json").write_text(json.dumps(scenario))
    game.write(scenario_id="s1", room_mode="scripted")
    if human:
        game.call(1, "kp/claim", {})
    events = []
    monkeypatch.setattr(game.app.extensions["socketio"], "emit", lambda *a, **kw: events.append(a))
    denied = game.call(1, "triggers", dict(trigger_id="1", notify_room=True), 409)
    assert denied["error"] == "visibility_denied" and not events
    assert not (game.directory / "messages.json").exists()
    catalog = game.book(1)["assets"]["materials"] if human else iter_scenario_trigger_catalog(scenario)
    assert [item["visibility"] for item in catalog] == ["kp_only", "player_visible"]
    assert build_trigger_message(scenario, 1) is None
    game.call(1, "triggers", dict(trigger_id=2, notify_room=True), 201)
    public = str(game.call(2, "messages"))
    assert "走廊通往大厅" in public and "绝密剧透内容" not in public
    assert any(event[0] == "room_messages_changed" for event in events)


def test_seat_event_reports_active_members_after_each_transition(game, monkeypatch):
    notifications = {}

    def emit(name, payload, **kwargs):
        if name == "kp_changed":
            notifications[kwargs["room"]] = payload

    monkeypatch.setattr(game.app.extensions["socketio"], "emit", emit)
    game.call(1, "kp/claim", {})
    game.call(2, "kp/claim", {})
    for route, body, active in [
        ("kp/requests/2/approve", {}, {"1", "2"}),
        ("kp/transfer", {"transfer_to": 2}, {"1", "2"}),
        ("kp/transfer", {"transfer_to": 1}, {"1", "2"}),
        ("kp/seats/2", None, {"1"}),
        ("kp/release-to-ai", {}, set()),
    ]:
        notifications.clear()
        game.call(1, route, body, method="DELETE" if body is None else "POST")
        recipients = {"user:1"} if not active else {"user:1", "user:2"}
        assert set(notifications) == recipients
        for event in notifications.values():
            assert event["room_id"] == "r-1"
            assert event["kp_revision"] == game.read()["kp_revision"]
            assert set(map(str, event["active_kp_ids"])) == active


def test_keeper_hp_commits_card_and_injury_together_once(game, monkeypatch):
    from trpg_server import room_rules

    game.call(1, "kp/claim", {})
    original = room_rules.save_room_info
    writes = []

    def capture(directory, info, **kw):
        member = info["members"][1]
        state = member["character_state"]
        writes.append((member["character_card"]["currentHp"], state["current_hp"],
                       len(state["injury_records"])))
        return original(directory, info, **kw)

    monkeypatch.setattr(room_rules, "save_room_info", capture)
    game.book(1, dict(action="hp", user_id=2, delta=-3))
    game.book(1, dict(action="hp", user_id=2, delta=8))
    assert writes == [(8, 8, 1), (12, 12, 2)]
    healed, damaged = game.read()["members"][1]["character_state"]["injury_records"]
    assert (healed["type"], healed["hp_before"], healed["hp_after"], healed["value"]) == ("heal", 8, 12, 4)
    assert (damaged["type"], damaged["hp_before"], damaged["hp_after"]) == ("damage", 11, 8)


def test_ending_refreshes_room_only_after_commit(game, monkeypatch):
    game.call(1, "kp/claim", {})
    game.call(3, "kp/claim", {})
    changes = []

    def emit(name, payload, **kw):
        if name == "room_members_changed":
            stored = game.read()
            changes.append((kw["room"], payload, bool(stored["completed_at"] and stored["interlude_request"])))

    monkeypatch.setattr(game.app.extensions["socketio"], "emit", emit)
    game.book(3, {"action": "ending"}, expected=403)
    assert not changes
    game.book(1, {"action": "ending"})
    assert changes == [("r-1", {"room_id": "r-1"}, True)]


def test_keeper_browser_regressions(tmp_path):
    run_keeper_browser(tmp_path, "human_kp_ui.html")


def run_keeper_browser(tmp_path, page_name, width=1440, extra_bundles=()):
    """Exercise the real browser bundles with fake HTTP/Socket.IO and a disposable profile."""
    import re
    import shutil
    import subprocess
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    browsers = [shutil.which(name) for name in ("chromium", "google-chrome", "msedge")]
    browsers.extend(["/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                     "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"])
    executable = next((path for path in browsers if path and Path(path).is_file()), None)
    if not executable:
        pytest.skip("Chromium browser unavailable")
    bundles = [root / "dist/public/js" / name for name in ("rooms.js", "chat.js", *extra_bundles)]
    if not all(path.exists() for path in bundles):
        pytest.skip("Build the frontend before running browser regression checks")
    page = root / "tests/tools" / page_name
    plugin = root / "data/plugins/investigator-book/ui"
    for path in [page, *bundles, plugin / "book.js", plugin / "book.css"]:
        shutil.copyfile(path, tmp_path / path.name)
    result = subprocess.run(
        [executable, "--headless", "--no-first-run", "--no-default-browser-check",
         "--disable-background-networking", "--disable-component-update", "--disable-sync",
         "--disable-extensions", "--host-resolver-rules=MAP * ~NOTFOUND",
         f"--user-data-dir={tmp_path / 'profile'}", f"--window-size={width},940",
         "--virtual-time-budget=2500", "--dump-dom", (tmp_path / page.name).as_uri()],
        capture_output=True, text=True, timeout=35, cwd=tmp_path,
    )
    assert result.returncode == 0, result.stderr[-1200:]
    output = re.search(r'<output id="result">(.*?)</output>', result.stdout, re.S)
    assert output, result.stderr[-1200:]
    assert output.group(1) == "PASS", output.group(1)
