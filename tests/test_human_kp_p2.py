"""V1.7 P2. A fresh server, storage root, role bindings and transport for each scenario."""
import json
import sqlite3
from contextlib import closing

import pytest

from test_human_kp_p1 import BOOK, game, run_keeper_browser
from trpg_server import keeper_copilot as advisor
from trpg_server.agents import player_roll
from trpg_server.room_log.model import build_document
from trpg_server.room_usage import load_room_usage


@pytest.fixture
def table(game, monkeypatch):
    # Keep turn order deterministic and avoid a random critical knocking out a fixture.
    members = game.read()["members"]
    for member in members:
        member["character_card"].update(attributes={"DEX": 55, "STR": 50, "SIZ": 50}, maxHp=50, currentHp=50)
        member["character_state"].update(max_hp=50, current_hp=50)
    game.write(members=members)
    monkeypatch.setattr(player_roll, "_PENDING", {})
    monkeypatch.setattr("trpg_server.routes.dice_rolls._ROLL_RATE_HITS", {})
    game.app.config.update(AI_PLATFORM_DIR=game.tmp_path / "config/aiplatform",
                           AI_PLATFORM_SECRET_DIR=game.tmp_path / "secrets",
                           ROLE_CONFIG_FILE=game.tmp_path / "config/roles/roles.json",
                           KP_PROMPT_FILE=game.tmp_path / "config/roles/kp.md")
    game.call(3, "kp/claim", {})
    game.call(2, "kp/claim", {})
    game.call(3, "kp/requests/2/approve", {})
    game.events = []
    monkeypatch.setattr(game.app.extensions["socketio"], "emit",
                        lambda event, body, **kw: game.events.append((event, body, kw.get("room"))))
    game.action = lambda uid, action, expected=200, **data: game.book(uid, dict(action=action, **data), expected=expected)
    game.view = lambda uid=3: game.book(uid)["extensions"]
    game.state = lambda: json.loads((game.directory / "state.json").read_text())
    game.note = lambda uid, body, expected=200, card=None: game.call(
        uid, BOOK + "book/r-1?card=" + str(card or uid), {"op": "send-kp-note", "body": body}, expected)
    game.db = game.tmp_path / "investigator-books/books.sqlite"
    return game


@pytest.fixture
def mock_platform(monkeypatch):
    requests = []
    monkeypatch.setattr(advisor.player_agent, "_platform_provider", lambda: "mock")
    monkeypatch.setattr(advisor.chat_helpers, "_load_enabled_platform", lambda provider: ("mock", {
        "config": {"base_url": "https://mock.invalid/v1", "api_key": "dummy"},
        "models": [{"id": "mock-chat", "enabled": True}],
    }))

    def send(url, **kwargs):
        requests.append(kwargs["payload"])
        return {"choices": [{"message": {"content": "密案草稿只给主持"}}],
                "usage": {"prompt_tokens": 72, "completion_tokens": 16, "total_tokens": 88}}

    monkeypatch.setattr(advisor, "post_with_retry", send)
    return requests


def test_copilot_uses_bounded_approved_context_and_categorized_billing(table, mock_platform, monkeypatch):
    from test_narrative_runtime import _bundle
    from trpg_server.agents.narrative.store import save_bundle
    g = table
    g.graph()
    bundle = _bundle()
    scene = bundle.node("room_hall")
    scene.body += "长剧本" * 16000 + "裁剪部分"
    scene.kp_notes = "无灯时出现第二道门"
    save_bundle(g.tmp_path / "scenarios/s1", bundle)
    g.action(3, "npc", id="npc_butler", location="room_hall", kp_notes="管家其实不识字")
    g.action(2, "flag", id="fog", value=True)
    g.action(3, "note", text="KP 留言不交给模型")
    g.note(4, "纸条也不交给模型")
    g.action(2, "intel", user_id=4, body="密函不能成为上下文")
    g.events.clear()
    rows = [dict(type="player", content="超出条数"), *[dict(type="player", content="公开"*7000) for _ in range(24)],
            dict(type="player", content="旧楼断电"), dict(type="kp", content="无风自动"),
            dict(type="private_intel", content="私密暗投"), dict(type="dice", content="暗投结果"),
            dict(type="kp", private=True, content="秘密对话"), dict(type="kp", content="限定", metadata={"revealed_to": [4]}),
            dict(type="player", content="暗骰标记", metadata={"audience": "dm"})]
    path = g.directory / "messages.json"
    path.write_text(json.dumps(rows))
    calls = []
    monkeypatch.setattr(advisor, "search_ruleset",
                        lambda *a, **kw: calls.append(kw) or [{"text": "规则依据" + "长"*60000}])
    g.action(2, "advisor", question="查什么技能" + "问"*1900, rules=True)
    prompt = "".join(row["content"] for row in mock_platform[0]["messages"])
    assert len(prompt) <= advisor.CONTEXT_LIMIT and "tools" not in mock_platform[0]
    assert "无灯时出现第二道门" in prompt and "裁剪部分" not in prompt
    assert calls[0]["ruleset_id"] == "coc7" and calls[0]["observer_is_dm"]
    for token in ("规则依据", "门厅正文", "管家其实不识字", "旧楼断电", "无风自动", "灯罩血迹", "fog"):
        assert token in prompt
    for token in ("超出条数", "私密暗投", "秘密对话", "限定", "暗骰标记", "暗投结果", "纸条也", "KP 留言", "密函不能"):
        assert token not in prompt
    assert len(g.events) == 2 and {room for _, _, room in g.events} == {"user:2", "user:3"}
    assert all(event == "keeper_changed" and body == {"room_id": "r-1"} for event, body, _ in g.events)
    saved = g.view()["advisor"][0]
    assert saved["author_id"] == "2" and saved["answer"] == "密案草稿只给主持"
    assert json.loads(path.read_text()) == rows
    assert not (g.tmp_path / "history/room-r-1-kp.json").exists()
    assert load_room_usage(g.directory)["sources"]["kp_copilot"] == {
        "requests": 1, "prompt_tokens": 72, "completion_tokens": 16, "total_tokens": 88}
    assert "密案草稿" not in (g.directory / "usage.json").read_text()
    g.action(3, "advisor", question="再简短一点")
    assert len(calls) == 1 and "密案草稿" in str(mock_platform[-1])
    assert load_room_usage(g.directory)["sources"]["kp_copilot"]["total_tokens"] == 176
    g.action(2, "clear_advisor")
    assert not g.view()["advisor"]


def test_advisor_errors_leave_no_conversation(table, monkeypatch):
    g = table
    before = g.read()
    g.action(1, "advisor", 403, question="越权")
    g.action(3, "advisor", 400, question=" ")
    g.action(3, "advisor", 400, question="问"*2001)
    monkeypatch.setattr(advisor.chat_helpers, "_load_enabled_platform", lambda *a, **kw: (None, None))
    assert g.action(3, "advisor", 503, question="未配置")["error"] == "advisor_unavailable"
    assert g.read() == before and not g.events
    g.write(room_mode="manual", ai_kp_enabled=False)
    assert g.action(2, "advisor", 409, question="已关闭")["error"] == "ai_disabled"
    assert not g.view()["advisor"]


def test_whisper_private_per_card_seen_and_branch(table):
    g = table
    for uid in (2, 3):
        g.note(uid, "不能自己给自己写", 403)
    g.note(4, "换卡", 403, card=1)
    for body in ("  ", "x"*2001, 17):
        g.note(4, body, 400)
    g.note(4, "我要溜进后门")
    assert {r for _, _, r in g.events} == {"user:2", "user:3"}
    assert all(n == "keeper_changed" and b == {"room_id": "r-1"} for n, b, _ in g.events)
    g.note(1, "我守在窗前")
    assert [row["body"] for row in g.personal(4)["whispers"]] == ["我要溜进后门"]
    assert "后门" not in str(g.personal(1))
    letters = g.view(2)["whispers"]
    assert len(letters) == 2 and letters[1]["sender"] == "调查员4" and letters[1]["can_reply"]
    key = letters[1]["id"]
    g.events.clear()
    g.action(1, "read_whisper", 403, id=key)
    g.action(2, "read_whisper", id=key)
    assert ("book_changed", {"room_id": "r-1"}, "user:4") in g.events
    assert g.personal(4)["whispers"][0]["seen_by_kp"] == 1
    assert not g.personal(1)["whispers"][0]["seen_by_kp"]
    with closing(sqlite3.connect(g.db)) as db:
        assert not db.execute("SELECT * FROM books").fetchall()
        assert not db.execute("SELECT * FROM shares").fetchall()
    node = g.call(1, "nodes", {}, 201)["data"]
    g.call(1, "nodes/"+node["filename"]+"/restore", {})
    assert not g.view()["whispers"] and not g.personal(4)["whispers"]
    g.action(2, "read_whisper", 404, id=key)
    g.note(4, "新的时间线")
    assert [row["body"] for row in g.view()["whispers"]] == ["新的时间线"]


def test_book_snapshot_precedes_sqlite_during_keeper_write(table, monkeypatch):
    """Overlap two real requests and verify the reader never opens SQLite before its room snapshot."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from flask import has_request_context, request
    from trpg_server import keeper_extensions, room_clock

    g = table
    g.note(4, "门口有人")
    key = g.view()["whispers"][0]["id"]
    writing, reading = Event(), Event()
    order = []
    read_whisper = keeper_extensions.read_whisper
    room_lock, connect = room_clock.room_lock, sqlite3.connect

    def pause_before_commit(db, info, ident):
        recipients = read_whisper(db, info, ident)
        assert db.in_transaction
        writing.set()
        assert reading.wait(5), "the investigator request did not start"
        return recipients

    def observe(resource):
        if has_request_context() and request.path == BOOK + "book/r-1" and request.method == "GET":
            order.append(resource)
            reading.set()

    def lock(directory):
        observe("room_lock")
        return room_lock(directory)

    def open_db(path, *args, **kwargs):
        if str(path) == str(g.db):
            observe("books.sqlite")
        return connect(path, *args, **kwargs)

    monkeypatch.setattr(keeper_extensions, "read_whisper", pause_before_commit)
    monkeypatch.setattr(room_clock, "room_lock", lock)
    monkeypatch.setattr(sqlite3, "connect", open_db)
    with ThreadPoolExecutor(max_workers=1) as pool:
        writer = pool.submit(_other_session, g, 3, "read_whisper", id=key)
        try:
            assert writing.wait(5), "the KP did not reach the SQLite write"
            book = g.personal(4)
        finally:
            reading.set()
        assert writer.result(timeout=5).status_code == 200
    assert order == ["room_lock", "books.sqlite"]
    assert book["whispers"][0]["id"] == key and book["whispers"][0]["seen_by_kp"] == 1


def test_keeper_only_notes_and_all_private_surfaces(table, mock_platform):
    from trpg_server.agents.context import AgentRequestContext
    g = table
    g.action(3, "note", text="未公开便签")
    ident = g.view(2)["notes"][0]["id"]
    g.action(2, "delete_note", 403, id=ident)
    g.action(1, "note", 403, text="越权")
    g.action(2, "advisor", question="未公开问题")
    g.note(4, "未公开纸条")
    g.call(4, "messages", {"content": "公共脚步声"}, 201)
    node = g.call(4, "nodes", {}, 201)["data"]
    public = [g.call(1, "messages"), node, g.call(1, "nodes/"+node["filename"]), g.personal(1),
              g.call(1, "/api/rooms/r-1"), build_document(g.directory, {}, data_dir=g.tmp_path, viewer_id=4, is_kp=False),
              (g.directory / "nodes" / node["filename"]).read_text()]
    g.action(3, "delete_note", id=ident)
    assert not g.view(2)["notes"]
    g.action(3, "note", text="未公开便签")
    g.call(3, "kp/release-to-ai", {})
    public.append(json.loads((g.tmp_path / "history/room-r-1-kp.json").read_text()))
    public.append(AgentRequestContext(room_dir=g.directory).room_state())
    assert "keeper_extensions" not in public[-1]
    g.call(1, "archive", {})
    public.append(json.loads((g.tmp_path / "room-archives/r-1.json").read_text()))
    for row in public:
        assert not any(key in str(row) for key in ("未公开便签", "未公开纸条", "未公开问题", "密案草稿"))


@pytest.mark.parametrize("enabled", [True, False])
def test_named_check_goes_to_real_dice_table_and_player_roll(table, enabled):
    g = table
    g.write(house_rules={"player_dice_roll": enabled})
    body = dict(user_id=4, skill="侦查", difficulty="hard", bonus_dice=-1, reason="辨认痕迹")
    for invalid in (dict(user_id=2), dict(skill="无此项"), dict(bonus_dice=-3), dict(difficulty="easy")):
        g.action(3, "request_check", 400, **{**body, **invalid})
    result = g.action(2, "request_check", **body)
    rid = result["request_id"]
    route = "dice-requests/" + rid
    try:
        pending = g.call(4, route)["data"]
        assert pending["roller"]["user_id"] == "4"
        assert pending["plan"]["penalty_dice"] == 1 and pending["plan"]["check"]["target"] == 37
        assert any(n == "player_dice_request" and b["request_id"] == rid for n,b,r in g.events)
        assert not (g.directory / "messages.json").exists()
        g.action(3, "request_check", 409, **body)
        g.call(1, route + "/roll", {}, 403)
        g.call(4, route + "/roll", {})
        g.call(4, route + "/roll", {}, 409)
        messages = g.call(1, "messages")["data"]
        assert len(messages) == 1 and messages[0]["type"] == "dice"
        assert "辨认痕迹" in messages[0]["content"]
        assert messages[0]["metadata"]["dice_roll"]["request_id"] == rid
        _assert_broadcast_room(g, messages[0])
    finally:
        player_roll._remove(rid)


def _assert_broadcast_room(g, saved):
    events = [(room, body) for name, body, room in g.events
              if name == "new_message" and body.get("id") == saved["id"]]
    assert len(events) == 1
    channel, payload = events[0]
    assert channel == payload.get("room_id") == "r-1"
    assert payload["type"] == saved["type"] and payload["content"] == saved["content"]
    assert "room_id" not in saved


def _stock(g, quantity=3):
    members = g.read()["members"]
    members[3]["character_card"]["equipment"] = [dict(name="火柴", quantity=quantity, notes="防潮", weight="1")]
    g.write(members=members)


def _request(g, command):
    mid = g.call(4, "messages", {"content": "【背包】"+command}, 201)["data"]["id"]
    assert any(row["message_id"] == mid for row in g.view()["bag_requests"])
    return mid


def test_backpack_rulings_once_atomic_and_manual(table):
    g = table
    g.write(ai_kp_enabled=False, room_mode="manual")
    _stock(g)
    for command, decision, remaining in [
        ("使用物品「火柴」×1", "bag_approve", 3),
        ("消耗物品「火柴」×1", "bag_reject", 3),
        ("消耗物品「火柴」×1", "bag_approve", 2),
        ("转交物品「火柴」×1 给「调查员1」#1", "bag_approve", 1),
    ]:
        mid = _request(g, command)
        g.action(2, decision, message_id=mid)
        g.action(3, "bag_approve", 409, message_id=mid)
        assert g.read()["members"][3]["character_card"]["equipment"][0]["quantity"] == remaining
        assert mid in g.state()["keeper_extensions"]["handled_bag_requests"]
        assert not g.view()["bag_requests"]
    assert g.read()["members"][0]["character_card"]["equipment"] == [
        {"name": "火柴", "quantity": 1, "notes": "防潮", "weight": "1"}]
    mid = _request(g, "消耗物品「火柴」×2")
    before = g.read()
    g.action(2, "bag_approve", 409, message_id=mid)
    assert g.read() == before
    g.action(3, "bag_reject", message_id=mid)
    receipts = [m for m in g.call(4, "messages")["data"] if m["type"] == "kp"]
    assert len(receipts) == 5
    for receipt in receipts:
        _assert_broadcast_room(g, receipt)


def _hosted(g):
    members = g.read()["members"]
    members[3]["control_mode"] = "ai"
    g.write(members=members)


def test_human_host_must_explicitly_trigger_ai_player(table, monkeypatch):
    from trpg_server.agents.player_agent import _room_context
    g = table
    _hosted(g)
    calls = []
    monkeypatch.setattr("trpg_server.routes.rooms_ai_players.cooldown_remaining", lambda *a: 0)
    tools = [dict(type="dice", content="工具公骰"),
             dict(type="dice", content="工具暗骰", metadata={"dark": True}),
             dict(type="kp_whisper", content="工具私密内容")]
    monkeypatch.setattr("trpg_server.routes.rooms_ai_players.run_player_turn",
                        lambda **kw: calls.append(kw) or dict(ok=True, content="我把手放在门上。", tool_messages=tools))
    g.call(1, "messages", {"content": "先在门外等。"}, 201)
    g.action(3, "note", text="门后有伏兵")
    g.call(2, "messages", {"content": "密道密门", "type": "kp", "metadata": {"private": True}}, 201)
    route = "members/4/ai-act"
    for uid in (1, 4):
        g.call(uid, route, {}, 403)
    g.call(2, route, {}, 403, header=3)
    assert not calls
    g.call(2, route, {"prompt": "不要把私密指示当做公开提示"})
    assert len(calls) == 1 and calls[0]["prompt"] is None
    prompt = _room_context(g.directory, g.read(), g.read()["members"][3])
    assert "门后有伏兵" not in prompt and "密道密门" not in prompt and "门外等" in prompt
    assert not (g.tmp_path / "history/room-r-1-kp.json").exists()
    assert g.call(1, "messages")["data"][-1]["metadata"]["ai_controlled"]
    stored = json.loads((g.directory/"messages.json").read_text())
    assert "工具公骰" in str(stored) and "工具暗骰" not in str(stored) and "工具私密内容" not in str(stored)
    assert "工具暗骰" not in str(g.events)
    g.call(3, "kp/release-to-ai", {})
    history = json.loads((g.tmp_path / "history/room-r-1-kp.json").read_text())
    assert str(history).count("我把手放在门上") == 1 and "密道密门" not in str(history)


def test_ai_player_not_published_if_room_rewound_or_ai_disabled(table, monkeypatch):
    g = table
    _hosted(g)
    route = "members/4/ai-act"
    g.write(ai_kp_enabled=False)
    assert g.call(3, route, {}, 409)["error"] == "ai_disabled"
    g.write(ai_kp_enabled=True)

    def rewind(**kw):
        g.write(dialogue_epoch="newer")
        return dict(ok=True, content="旧分支的回复")
    monkeypatch.setattr("trpg_server.routes.rooms_ai_players.cooldown_remaining", lambda *a: 0)
    monkeypatch.setattr("trpg_server.routes.rooms_ai_players.run_player_turn", rewind)
    assert g.call(3, route, {}, 409)["error"] == "stale_ai_turn"
    assert not (g.directory / "messages.json").exists()


NPC = dict(name="守桥人", hp=27, dex=93, skills={"格斗": 61, "闪避": 48, "射击": 69},
           weapons=[{"name": "手枪", "skill": "射击(手枪)", "damage": "1D6",
                     "range": "15 yards", "attacks": "1", "ammo": "6", "note": "这是秘密武器备注"}])


def test_combat_full_control_and_http_socket_redaction(table):
    g = table
    g.action(1, "combat_start", 403, player_ids=[4], npcs=[NPC])
    g.action(2, "combat_start", 400, player_ids=[3], npcs=[NPC])
    g.action(2, "combat_start", player_ids=[4], npcs=[NPC])
    g.action(3, "combat_start", 409, player_ids=[4], npcs=[NPC])
    state = g.view()["combat"]
    assert state["npc_turn"] and state["current"] == "守桥人" and state["order"][0]["hp"] == 27
    assert "秘密武器备注" in str(state["weapons"])
    g.call(2, "combat", expected=403, header=1)
    assert g.call(3, "combat")["data"]["can_act"]
    for uid in [1, 4]:
        panel = g.call(uid, "combat")["data"]
        assert not panel["is_manager"] and not panel["can_advance"] and not panel["can_act"]
        assert panel["log"] == [] and "hp" not in panel["order"][0] and "dex" not in panel["order"][0]
        for move in ("end", "next", "delay"):
            g.call(uid, "combat/action", {"action": move}, 403)
    messages = {r: b for n,b,r in g.events if n == "combat_updated"}
    assert messages["user:2"]["order"][0]["hp"] == 27
    assert "hp" not in messages["user:1"]["order"][0]
    assert "r-1" not in messages
    g.action(3, "combat_add", npc=dict(name="另一只怪物", hp=14, dex=2))
    g.action(3, "combat_act", 409, actor="另一只怪物", move="skip")
    g.action(2, "combat_act", move="attack", target="调查员4")
    assert g.view()["combat"]["current"] == "调查员4"
    assert not player_roll.list_pending("r-1")
    assert "秘密武器备注" not in str(g.call(1, "combat"))
    assert all(" / 61" not in str(body) for _, body, room in g.events if room in ("r-1", "user:1", "user:4"))
    g.action(3, "combat_act", 409, move="attack", target="守桥人")
    assert g.call(4, "combat")["data"]["can_act"]
    assert "hp" not in g.call(4, "combat")["data"]["targets"][0]
    g.call(2, "combat/action", {"action": "next"})
    assert g.view()["combat"]["current"] == "另一只怪物"
    g.action(3, "combat_act", move="delay")
    g.action(3, "combat_end")
    assert not g.call(1, "combat")["data"]["active"]
    assert g.view()["combat"] is None
    final = [b for n,b,r in g.events if n == "combat_updated" and r == "user:1"][-1]
    assert not final["active"] and final["log"] == []


@pytest.mark.parametrize("move,options", [
    ("shoot", {"weapon": "手枪"}), ("maneuver", {"maneuver": "disarm"}),
    ("delay", {}), ("skip", {}),
])
def test_combat_npc_choices(table, move, options):
    g = table
    g.action(3, "combat_start", player_ids=[4], npcs=[NPC])
    g.action(2, "combat_act", move=move, target="调查员4", **options)
    assert g.view()["combat"]["current"] == "调查员4"
    if move == "shoot":
        assert g.state()["combat"]["combatants"]["守桥人"]["ammo"]["手枪"] == 5
    g.call(2, "combat/action", {"action": "end"})
    assert not g.view()["combat"]


def test_next_npc_turn_forfeited_only_once(table):
    g = table
    g.action(2, "combat_start", player_ids=[4], npcs=[NPC])
    g.action(3, "combat_act", move="skip_next")
    g.action(2, "combat_next")
    g.action(2, "combat_next")
    assert g.view()["combat"]["current"] == "调查员4"
    g.action(2, "combat_next")
    assert g.view()["combat"]["current"] == "守桥人"


def test_archive_blocks_all_p2_writes_before_side_effects(table, mock_platform):
    g = table
    _hosted(g)
    g.write(archived=True)
    assert g.view()["archived"]
    g.events.clear()
    for action in ("advisor", "clear_advisor", "read_whisper", "note", "delete_note", "bag_approve",
                   "bag_reject", "request_check", "combat_start", "combat_add", "combat_act",
                   "combat_next", "combat_end"):
        assert g.action(2, action, 409)["error"] == "room_archived"
    for path in ("members/4/ai-act", "combat/action", "dice-requests/1/force", "dice-requests/1/cancel"):
        assert g.call(3, path, {}, 409)["error"] == "room_archived"
    assert g.note(1, "归档后不应写入", 409)["error"] == "room_archived"
    assert not g.events and not mock_platform
    assert not g.view()["whispers"] and not g.view()["notes"]


@pytest.mark.parametrize("width", [1440, 390])
def test_p2_keeper_browser(tmp_path, width):
    run_keeper_browser(tmp_path, "human_kp_p2_ui.html", width, ("props/prop-editor.js", "combat.js", "diceTable.js"))


def _other_session(g, uid, action, **fields):
    """Each simultaneous request gets a separate Flask session, as on two devices."""
    from test_chat_turn_pipeline import _login
    client = g.app.test_client()
    _login(client, uid, "user" + str(uid), "USER")
    return client.post(BOOK+"keeper/r-1", json=dict(action=action, **fields),
                       headers={"X-CSRF-Token": "csrf", "X-Book-User": str(uid)})


def test_advisor_double_submit_and_clear_during_remote_call(table, mock_platform, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    g = table
    started, release = Event(), Event()
    complete = advisor.post_with_retry

    def slow(*args, **kwargs):
        started.set()
        assert release.wait(8)
        return complete(*args, **kwargs)
    monkeypatch.setattr(advisor, "post_with_retry", slow)
    with ThreadPoolExecutor(max_workers=1) as pool:
        response = pool.submit(_other_session, g, 2, "advisor", question="这个回答稍后到")
        try:
            assert started.wait(4)
            assert g.action(2, "advisor", 409, question="重复提交")["error"] == "advisor_busy"
            g.action(3, "note", text="等待期间另一位 KP 仍能编辑")
            g.action(3, "clear_advisor")
        finally:
            release.set()
        result = response.result(timeout=5)
    assert result.status_code == 409 and result.get_json()["error"] == "advisor_stale"
    assert "密案草稿" not in result.get_data(as_text=True)
    assert not g.view()["advisor"] and g.view()["notes"][0]["author_id"] == "3"
    assert len(mock_platform) == 1
    assert load_room_usage(g.directory)["sources"]["kp_copilot"]["total_tokens"] == 88
    g.action(2, "advisor", question="重新提问")
    assert len(g.view()["advisor"]) == 1


@pytest.mark.parametrize("change,status", [("rewind", 409), ("revoked", 403), ("archive", 409)])
def test_advisor_rechecks_seat_archive_and_branch_after_completion(table, mock_platform, monkeypatch, change, status):
    g = table

    def complete(*args):
        if change == "rewind":
            g.write(dialogue_epoch=11)
        elif change == "revoked":
            members = g.read()["members"]
            members[1]["kp_seat"] = None
            g.write(members=members)
        else:
            g.write(archived=True)
        return "不能再读的回复"
    monkeypatch.setattr(advisor, "_complete", complete)
    response = g.action(2, "advisor", status, question="过期")
    assert "不能再读的回复" not in str(response) and not g.view()["advisor"]
    assert not g.events


def test_advisor_provider_failure_and_config_without_usable_models(table, mock_platform, monkeypatch):
    g = table
    def down(*args, **kwargs):
        raise RuntimeError("private provider failure echoes the question and secret key")
    monkeypatch.setattr(advisor, "post_with_retry", down)
    result = g.action(2, "advisor", 502, question="无人知晓的秘密")
    assert result["error"] == "advisor_failed" and "private" not in str(result)
    monkeypatch.setattr(advisor.chat_helpers, "_load_enabled_platform",
                        lambda _: ("mock", {"config": {"base_url": "https://mock.invalid", "api_key": "x"},
                                             "models": [{"enabled": False}]}))
    assert g.action(2, "advisor", 503, question="平台不可用")["error"] == "advisor_unavailable"
    assert not g.view()["advisor"] and not g.events and not (g.directory / "usage.json").exists()


def test_no_platform_on_empty_installation(table):
    assert table.action(3, "advisor", 503, question="房间初次使用")["error"] == "advisor_unavailable"
    assert not table.events and not table.view()["advisor"]


def test_unauthorized_owner_wrong_user_and_missing_header_denied(table, mock_platform):
    g = table
    for action in ("advisor", "clear_advisor", "read_whisper", "note", "delete_note", "bag_approve",
                   "bag_reject", "request_check", "combat_start", "combat_add", "combat_act",
                   "combat_next", "combat_end"):
        g.action(1, action, 403)
        g.book(2, dict(action=action), expected=403, header=3)
    assert not mock_platform and not g.events
    g.book(1, expected=403)
    g.book(3, expected=403, header=2)
    client = g.app.test_client()
    no_session = client.get(BOOK+"keeper/r-1", headers={"X-Book-User": "3"})
    assert no_session.status_code == 401 and "no-store" in no_session.cache_control.to_header()
    from test_chat_turn_pipeline import _login
    _login(client, 3, "user3", "USER")
    for url in (BOOK+"keeper/r-1", "/api/rooms/r-1/combat"):
        response = client.get(url)
        assert response.status_code == 403 and response.headers["Cache-Control"] == "private, no-store"
    g.call(3, "kp/release-to-ai", {})
    g.book(3, expected=403)
    g.book(1, expected=403)
    g.note(4, "没有真人 KP", 403)


def test_whisper_membership_card_changes_and_reply_binding(table):
    g = table
    g.note(4, "旧角色的秘密")
    slip = g.view()["whispers"][0]
    original = g.read()["members"]
    for patch in (dict(kp_suspended=True), dict(is_active=False), dict(status="removed"),
                  dict(room_role="observer"), dict(character_card=None)):
        members = g.read()["members"]
        members[3] = {**original[3], **patch}
        g.write(members=members)
        g.note(4, "越权", 403)
    original[3]["character_card"]["id"] = "other"
    g.write(members=original)
    assert not g.view()["whispers"][0]["can_reply"]
    assert g.action(2, "intel", 409, user_id=4, body="回信", recipient_card=slip["card"])["error"] == "whisper_card_changed"
    assert not g.call(4, BOOK+"book/r-1?card=other")["whispers"]
    assert not g.personal(4)["whispers"]
    g.note(4, "换卡后", card="other")
    current = g.view()["whispers"][0]
    g.action(2, "intel", user_id=4, body="只给当前角色", recipient_card=current["card"])
    assert g.call(4, BOOK+"book/r-1?card=other")["private_intel"][0]["text"] == "只给当前角色"


def test_note_limit_and_advisor_separation(table, mock_platform):
    from trpg_server.agents.room_state import mutate_room_state
    g = table
    rows = [dict(id=str(i), author_id="2", author_name="副 KP", text=f"备忘第{i}条", created_at="now")
            for i in range(200)]
    mutate_room_state(g.directory, lambda st: st.setdefault("keeper_extensions", {}).update(notes=rows))
    for bad in ("", " " * 10, "x"*2001, None):
        g.action(3, "note", 400, text=bad)
    g.action(3, "note", text="备忘末尾")
    notes = g.view(2)["notes"]
    assert len(notes) == 200 and notes[0]["id"] == "1" and notes[-1]["author_id"] == "3"
    g.action(3, "advisor", question="自由房")
    assert "备忘末尾" not in str(mock_platform)
    g.action(3, "clear_advisor")
    assert g.view()["notes"] == notes


def test_physical_roll_attribute_and_archive_at_resolution(table):
    g = table
    g.write(house_rules={"player_dice_roll": False, "dice_reroll_mode": "unlimited"})
    rid = g.action(2, "request_check", user_id="4", skill="DEX", bonus_dice=2, difficulty="extreme")["request_id"]
    path = "dice-requests/" + rid
    try:
        pending = g.call(4, path)["data"]
        assert pending["plan"]["check"]["target"] == 11 and pending["plan"]["bonus_dice"] == 2
        for action in ("begin", "force", "cancel"):
            g.call(1, path+"/"+action, {}, 403)
        g.call(3, path+"/force", {}, 403, header=4)
        g.call(4, path+"/begin", {})
        g.call(4, path+"/faces", {"faces": [1, 2]}, 400)
        g.call(4, path+"/faces", {"faces": [9, 4, 5, 3]})
        card = g.call(4, "messages")["data"]
        assert len(card) == 1 and card[0]["metadata"]["dice_roll"]["roll"] == 34
        g.call(4, path+"/reroll", {}, 409)
        g.call(4, path+"/complete", {})
    finally:
        player_roll._remove(rid)
    rid = g.action(3, "request_check", user_id="4", skill="侦查")["request_id"]
    path = "dice-requests/" + rid
    try:
        g.write(archived=True)
        for action in ("begin", "roll", "faces", "options", "reroll", "confirm", "complete"):
            assert g.call(4, path+"/"+action, {}, 409)["error"] == "room_archived"
        player_roll._expire(rid)
        assert g.call(4, "messages")["data"] == card
    finally:
        player_roll._remove(rid)


@pytest.mark.parametrize("lost", ["issuer", "epoch", "card", "suspension"])
def test_named_check_invalidated_before_roll(table, lost):
    g = table
    rid = g.action(2, "request_check", user_id=4, skill="侦查")["request_id"]
    try:
        if lost == "issuer":
            g.call(2, "kp/step-down", {})
        elif lost == "epoch":
            g.write(dialogue_epoch=9)
        else:
            members = g.read()["members"]
            if lost == "card":
                members[3]["character_card"]["id"] = "new"
            else:
                members[3]["kp_suspended"] = True
            g.write(members=members)
        result = g.call(4, "dice-requests/"+rid+"/roll", {}, 409)
        assert result["error"] == "resolve_failed"
        assert not player_roll.list_pending("r-1") and not (g.directory/"messages.json").exists()
    finally:
        player_roll._remove(rid)


def test_simultaneous_backpack_approval_one_receipt_and_nonce(table):
    from concurrent.futures import ThreadPoolExecutor
    g = table
    _stock(g)
    cmd = "消耗物品「火柴」×2〔a0b1c2d3e4f5〕，点灯"
    mid = _request(g, cmd)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(_other_session, g, uid, "bag_approve", message_id=mid) for uid in (2, 3)]
        assert sorted(f.result(timeout=5).status_code for f in futures) == [200, 409]
    assert g.read()["members"][3]["character_card"]["equipment"][0]["quantity"] == 1
    assert g.state()["keeper_extensions"]["handled_bag_requests"] == [mid]
    g.call(4, "messages", {"content": "【背包】" + cmd}, 201)
    assert not g.view()["bag_requests"]
    assert len([r for r in g.call(1, "messages")["data"] if r["type"] == "kp"]) == 1


def test_bag_transfer_is_atomic_even_if_recipient_fails(table, monkeypatch):
    from trpg_server import room_rules
    g = table
    _stock(g)
    mid = _request(g, "转交物品「火柴」×1 给「调查员1」#1")
    before = g.read()

    def conflict(*args, **kwargs):
        raise room_rules.RuleOperationError("测试接收方冲突")
    with monkeypatch.context() as patch:
        patch.setattr(room_rules, "add_item", conflict)
        g.action(2, "bag_approve", 400, message_id=mid)
    assert g.read() == before and g.view()["bag_requests"][0]["message_id"] == mid
    members = before["members"]
    members[0]["character_card"]["id"] = "changed"
    g.write(members=members)
    assert g.action(3, "bag_approve", 409, message_id=mid)["error"] == "bag_binding_changed"
    g.action(2, "bag_reject", message_id=mid, reason="重新申请")
    assert "重新申请" in g.call(1, "messages")["data"][-1]["content"]


def test_bag_weapon_and_rewind_do_not_double_charge(table):
    g = table
    members = g.read()["members"]
    members[3]["character_card"]["weapons"] = [NPC["weapons"][0]]
    g.write(members=members)
    mid = _request(g, "转交武器「手枪」×1 给「调查员1」#1")
    node = g.call(1, "nodes", {}, 201)["data"]
    g.action(3, "bag_approve", message_id=mid)
    assert g.read()["members"][0]["character_card"]["weapons"] == NPC["weapons"]
    assert not g.read()["members"][3]["character_card"]["weapons"]
    g.call(1, "nodes/"+node["filename"]+"/restore", {})
    assert not g.view()["bag_requests"]
    g.action(2, "bag_approve", 409, message_id=mid)


def test_dialogue_filters_imported_private_markers(table, mock_platform):
    g = table
    rows = [dict(type="player", content="先开门"), dict(type="kp", content="警告", metadata={"dark": True}),
            dict(type="player", content="暗投详情", metadata={"dice_roll": {"secret": True}})]
    for key in ("kp_whisper", "kp_copilot", "keeper_extensions"):
        g.call(4, "messages", {"type": key, "content": "误发"}, 400)
        g.call(4, "messages", {"content": "误发", "metadata": {key: "绝密"}}, 400)
        rows.extend([dict(type=key, content="绝密"), dict(type="kp", metadata={key: "绝密"}, content="绝密")])
    (g.directory/"messages.json").write_text(json.dumps(rows))
    g.action(3, "advisor", question="内容")
    assert "先开门" in str(mock_platform)
    assert all(word not in str(mock_platform) for word in ("绝密", "暗投详情", "警告"))
    assert "绝密" not in str(g.call(1, "messages"))
    assert "绝密" not in str(build_document(g.directory, {}, data_dir=g.tmp_path, viewer_id=1))
    g.call(1, "archive", {})
    assert "绝密" not in str(g.call(1, "archive"))
    assert "绝密" not in (g.tmp_path/"room-archives/r-1.json").read_text()


@pytest.mark.parametrize("rewound", [False, True])
def test_player_combat_roll_and_rewind_protect_npc_information(table, rewound):
    g = table
    members = g.read()["members"]
    members[3]["character_card"]["skills"].append(dict(name="格斗", value=75))
    g.write(members=members)
    g.action(3, "combat_start", player_ids=[4], npcs=[NPC])
    g.action(2, "combat_next")
    before = g.view()["combat"]
    g.action(2, "combat_next", 409, turn=before["turn"] + 1, id=before["id"])
    result = g.call(4, "combat/action", dict(action="attack", actor="调查员4", target="守桥人", defense="dodge"))
    rid = result["data"]["request_id"]
    g.events.clear()
    try:
        if rewound:
            g.write(dialogue_epoch="revision-02")
            g.call(4, "dice-requests/"+rid+"/roll", {}, 409)
            assert g.view()["combat"] == before
        else:
            roll = g.call(4, "dice-requests/"+rid+"/faces", {"faces": [0, 1]})["data"]
            assert roll["summary"] == "战斗行动已结算"
            assert g.view()["combat"]["current"] == "守桥人"
            g.call(4, "dice-requests/"+rid+"/complete", {})
            public = [payload for _, payload, room in g.events if room in ("r-1", "user:4", "user:1")]
            assert public
            for row in [roll, *public]:
                assert "秘密武器备注" not in str(row)
                assert "defense_level" not in str(row) and "defense_roll" not in str(row)
                for participant in row.get("order", []):
                    if not participant.get("is_player"):
                        assert not set(participant).intersection({"hp", "dex", "skills", "armor", "weapons"})
    finally:
        player_roll._remove(rid)


def test_named_check_timeout_or_kp_force_settles_once(table):
    g = table
    for method in ("force", "timeout"):
        rid = g.action(2, "request_check", user_id=4, skill="侦查")["request_id"]
        try:
            if method == "force":
                g.call(3, f"dice-requests/{rid}/force", {})
            else:
                player_roll._expire(rid)
            cards = [msg for msg in g.call(4, "messages")["data"]
                     if msg["metadata"]["dice_roll"]["request_id"] == rid]
            assert len(cards) == 1 and cards[0]["type"] == "dice"
        finally:
            player_roll._remove(rid)
