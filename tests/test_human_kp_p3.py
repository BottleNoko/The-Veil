"""Phase 3. All room, platform, book and history paths belong to the isolated game."""
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace

import pytest

from test_human_kp_p1 import BOOK, game, run_keeper_browser
from test_human_kp_p2 import _other_session, mock_platform, table
from trpg_server import keeper_bookkeeper as bk, keeper_copilot as advisor, room_clock
from trpg_server.agents import player_roll
from trpg_server.agents.context import AgentRequestContext
from trpg_server.agents.tools.private_intel import branch
from trpg_server.room_log.model import build_document
from trpg_server.room_usage import load_room_usage


@pytest.fixture
def model(table, mock_platform, monkeypatch):
    output = SimpleNamespace(calls=[], items=[], summary="仅守密人记账摘要", raw=None, pause=None)

    def chat(url, **kwargs):
        assert not room_clock._held_paths()
        assert kwargs["label"] == "kp_bookkeeper"
        assert kwargs["max_retries"] == 0
        output.calls.append(kwargs["payload"])
        if output.pause:
            output.pause()
        answer = output.raw if output.raw is not None else json.dumps(
            dict(summary=output.summary, items=output.items), ensure_ascii=False)
        return {"choices": [{"message": {"content": answer}}],
                "usage": {"prompt_tokens": 52, "completion_tokens": 17, "total_tokens": 69}}

    monkeypatch.setattr(advisor, "post_with_retry", chat)
    return output


def _propose(g, model, *items):
    model.items = [dict(reason="幕后记账理由", **row) for row in items]
    result = g.action(2, "analyze_suggestions")
    card = g.view(3)["suggestions"][-1]
    assert result["suggestion_id"] == card["id"]
    return card


def _choose(card, *kinds):
    return dict(suggestion_id=card["id"],
                item_ids=[i["id"] for i in card["items"] if not kinds or i["kind"] in kinds])


def test_graph_suggestions_are_private_bounded_and_billed(table, model):
    from test_narrative_runtime import _bundle
    from trpg_server.agents.narrative.store import save_bundle
    from trpg_server.agents.telemetry import USAGE_FILENAME

    g = table
    g.graph()
    bundle = _bundle()
    bundle.node("room_hall").body += "门厅描述" * 12000 + "场景被截断"
    bundle.node("room_hall").kp_notes = "幕后场景备注"
    bundle.node("room_hall").objects.append(dict(id="sealed", name="幕后箱", visibility="kp_only"))
    save_bundle(g.tmp_path / "scenarios/s1", bundle)
    g.note(4, "秘密纸条")
    g.action(3, "note", text="内部留言")
    g.action(2, "intel", user_id=4, body="密函机密")
    rows = [dict(type="player", content="窗口外首条"),
            *[dict(type="player", content="长对话"*3000) for _ in range(21)],
            dict(id="basis", type="kp", content="偏厅铃声"),
            dict(type="kp", metadata={"revealed_to": [4]}, content="局部秘密"),
            dict(type="private_intel", content="密函机密"), dict(type="player", content="暗投数字", dark_roll=True),
            dict(type="player", content="桌外闲谈", metadata=dict(ooc=True)),
            dict(type="player", content="/check 不应注入")]
    path = g.directory / "messages.json"
    path.write_text(json.dumps(rows))
    before = g.book(3)
    g.events.clear()
    card = _propose(g, model,
        dict(kind="move", id="room_cellar", scope="party"),
        dict(kind="npc", id="npc_butler", location="room_hall", status="紧张", attitude=-2, kp_notes="线人"),
        dict(kind="reveal", id="clue_blood", user_id=4),
        dict(kind="reveal", id="room_hall/obj_lamp"),
        dict(kind="flag", id="light", value=True),
        dict(kind="clock", id="clock_flood", delta=2),
        dict(kind="hp", user_id=4, delta=-3),
        dict(kind="san", user_id="4", delta=-1),
        dict(kind="item", user_id="4", name="钥匙", delta=1),
        dict(kind="check_hint", user_id="4", skill="侦查", difficulty="hard", bonus_dice=-1),
        dict(kind="reveal", id="clue_truth"), dict(kind="reveal", id="room_hall/sealed"),
        dict(kind="reveal", id="npc_butler"), dict(kind="move", id="npc_butler"),
        dict(kind="move", id="missing"), dict(kind="npc", id="missing", attitude=-1),
        dict(kind="npc", id="npc_butler", location="clue_truth"),
        dict(kind="flag", id="n", value=[]), dict(kind="clock", id="bad", delta=-11),
        dict(kind="hp", user_id=2, delta=-4), dict(kind="hp", user_id=4, delta=True),
        dict(kind="item", user_id=4, name="假货", delta=1, action="intel"),
        dict(kind="ending"), dict(kind="check_hint", user_id=4, skill="侦查", difficulty="hard", bonus_dice=3))
    assert len(card["items"]) == 10 and card["status"] == "pending"
    assert card["trigger"] == "manual" and card["basis_message_id"] == "basis"
    assert g.state()["keeper_extensions"]["suggestions_epoch"] == branch(g.read())
    assert "tools" not in model.calls[0]
    prompt = "".join(m["content"] for m in model.calls[0]["messages"])
    assert len(prompt) <= bk.CONTEXT_LIMIT
    for key in ("门厅正文", "幕后场景备注", "room_cellar", "npc_butler", "clue_blood", "调查员4", "偏厅铃声"):
        assert key in prompt
    for key in ("场景被截断", "窗口外首条", "内部留言", "密函机密", "暗投数字", "局部秘密", "秘密纸条",
                "桌外闲谈", "不应注入", "clue_truth", "幕后箱"):
        assert key not in prompt
    assert json.loads(path.read_text()) == rows
    assert g.book(3)["world"] == before["world"] and g.book(3)["players"] == before["players"]
    assert {r for n, b, r in g.events} == {"user:2", "user:3"}
    assert all(n == "keeper_changed" and b == {"room_id": "r-1"} for n, b, r in g.events)
    assert load_room_usage(g.directory)["sources"]["kp_bookkeeper"] == {
        "requests": 1, "prompt_tokens": 52, "completion_tokens": 17, "total_tokens": 69}
    usage = json.loads((g.tmp_path / "logs" / USAGE_FILENAME).read_text().splitlines()[-1])
    assert usage["source"] == usage["task"] == usage["agent_id"] == "kp_bookkeeper"
    assert "幕后" not in str(usage)
    g.action(3, "apply_suggestions", 409, **_choose(card))
    result = g.action(3, "apply_suggestions", **_choose(card, "move", "npc", "reveal", "flag", "clock", "hp", "san", "item"))
    assert result["applied"] == 9 and not result.get("remaining")
    view = g.book(2)
    world = view["world"]
    assert world["location"] == "room_cellar" and world["flags"]["light"] is True
    assert world["clocks"]["clock_flood"]["value"] == 2
    assert next(n for n in view["npcs"] if n["id"] == "npc_butler")["state"]["attitude"] == -2
    assert "灯罩血迹" in str(g.personal(4)["discoveries"]) and "灯罩血迹" not in str(g.personal(1)["discoveries"])
    assert "提灯" in str(g.personal(1)["discoveries"])
    member = g.read()["members"][3]
    assert member["character_state"]["current_hp"] == 47 and member["character_state"]["current_san"] == 59
    assert any(i["name"] == "钥匙" for i in member["character_card"]["equipment"])
    assert ("room_members_changed", {"room_id": "r-1"}, "r-1") in g.events
    assert ("book_changed", {"room_id": "r-1"}, "user:4") in g.events
    assert not player_roll._PENDING
    check = _choose(card, "check_hint")
    g.action(2, "apply_suggestions", 409, **check)
    rid = g.action(3, "apply_suggestions", push_check=True, **check)["request_id"]
    try:
        g.call(4, "dice-requests/" + rid + "/roll", {})
        assert "幕后记账理由" not in str(g.call(4, "messages"))
    finally:
        player_roll._remove(rid)
    assert g.view()["suggestions"][-1]["status"] == "applied"
    g.action(2, "apply_suggestions", 409, **_choose(card, "hp"))
    g.action(3, "dismiss_suggestion", 409, suggestion_id=card["id"])


def test_partial_and_concurrent_approval(table, model):
    g = table
    card = _propose(g, model, dict(kind="hp", user_id=4, delta=-2), dict(kind="clock", id="雨量", delta=2),
                    dict(kind="item", user_id=4, name="不在背包", delta=-1), dict(kind="flag", id="flag", value=2))
    g.action(2, "apply_suggestions", 400, suggestion_id=card["id"], item_ids=[])
    g.action(1, "apply_suggestions", 403, **_choose(card))
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(_other_session, g, u, "apply_suggestions", **_choose(card, "hp", "clock")) for u in (2, 3)]
        responses = [f.result(timeout=10) for f in futures]
    assert sorted(r.status_code for r in responses) == [200, 409]
    assert next(r.get_json()["error"] for r in responses if r.status_code == 409) == "suggestion_already_handled"
    assert g.read()["members"][3]["character_state"]["current_hp"] == 48
    assert g.book(2)["world"]["clocks"]["雨量"]["value"] == 2
    saved = g.view()["suggestions"][-1]
    assert all(item["applied_by"] in ("2", "3") and item["applied_at"] for item in saved["items"][:2])
    g.action(3, "apply_suggestions", 409, **_choose(card, "item"))
    g.action(2, "dismiss_suggestion", **_choose(card, "item"))
    assert g.action(2, "dismiss_suggestion", suggestion_id=card["id"])["dismissed"] == 1
    assert "flag" not in g.book(2)["world"]["flags"]
    assert [i["status"] for i in g.view()["suggestions"][-1]["items"]] == ["applied"] * 2 + ["dismissed"] * 2


def _rule(g, mode, status=200):
    return g.call(1, "house-rules", {"house_rules": {"kp_bookkeeper_mode": mode}}, status, method="PUT")


@pytest.mark.parametrize("mode", ["after_kp", "after_player"])
def test_rules_and_async_public_speech_only(table, model, monkeypatch, mode):
    g = table
    g.graph()
    spec = g.call(1, "house-rules")["data"]["definitions"]["kp_bookkeeper_mode"]
    assert spec["group"] == "ai_kp" and spec["default"] == "manual" and spec["ai_prompt"] is False
    assert set(spec["option_labels"][mode]) == {"zh-CN", "en-US"}
    _rule(g, "other", 400)
    threads = []
    original = bk.schedule_auto

    def track(*args):
        thread = original(*args)
        if thread:
            threads.append(thread)
    monkeypatch.setattr(bk, "schedule_auto", track)
    g.call(4, "messages", {"content": "默认手动"}, 201)
    _rule(g, mode)
    assert g.view()["bookkeeper_mode"] == mode
    assert {room for name, _, room in g.events if name == "keeper_changed"} == {"user:2", "user:3"}
    for uid, kind, text, meta in [
        (4, "player", "/roll", {}), (4, "player", "投骰", {"command": "dice"}),
        (3, "player", "桌外", {"ooc": True}), (1, "player", "桌外", {"ooc": True}),
        (4, "player", "暗投", {"dark": True}), (3, "kp", "私信", {"revealed_to": [4]}),
        (4, "dice", "骰卡", {}), (3, "player", "主持桌外", {}),
        (2, "kp", "系统生成的回复", {"server_narration": True}),
        (4, "player", "【背包】使用物品「铅笔」×1", {}),
        ((4 if mode == "after_kp" else 3), ("player" if mode == "after_kp" else "kp"), "另一方", {}),
    ]:
        g.call(uid, "messages", dict(type=kind, content=text, metadata=meta), 201)
    g.call(4, "messages", dict(content="根级桌外", ooc=True), 201)
    g.call(4, "messages", dict(content="根级非公开", private=True), 400)
    assert not threads
    uid = 2 if mode == "after_kp" else 4
    speech = dict(type="kp" if uid == 2 else "player", content="门外传来脚步声")
    entered, release = Event(), Event()

    def slow():
        entered.set()
        assert release.wait(5)
    model.pause = slow
    try:
        message = g.call(uid, "messages", speech, 201)["data"]
        assert entered.wait(5)
        assert g.action(3, "analyze_suggestions", 409)["error"] == "bookkeeper_busy"
        g.call(uid, "messages", dict(speech, content="期间不排队"), 201)
        assert len(threads) == 1 and not g.view()["suggestions"]
    finally:
        release.set()
        for thread in threads:
            thread.join(5)
    card = g.view()["suggestions"][-1]
    assert card["basis_message_id"] == message["id"] and card["trigger"] == mode
    assert "期间不排队" not in str(model.calls[0]) and len(model.calls) == 1
    for excluded in ("根级桌外", "根级非公开", "主持桌外", "暗投", "私信"):
        assert excluded not in str(model.calls[0])
    if mode == "after_kp":
        g.call(3, "messages", dict(speech, metadata={"kp_speak_mode": "npc", "npc_id": "npc_butler"}), 201)
        threads[-1].join(5)
        assert len(model.calls) == 2
    count = len(threads)
    for changes in (dict(archived=True), dict(archived=False, ai_kp_enabled=False)):
        g.write(**changes)
        g.call(uid, "messages", speech, 201)
        assert len(threads) == count
    g.write(ai_kp_enabled=True)
    g.call(3, "kp/release-to-ai", {})
    g.call(3 if mode == "after_kp" else 4, "messages", speech, 201)
    assert len(threads) == count


def test_auto_failure_never_breaks_chat(table, model, monkeypatch, caplog):
    g = table
    _rule(g, "after_player")
    model.raw = "私有提示词绝不写日志"
    threads = []
    schedule = bk.schedule_auto
    monkeypatch.setattr(bk, "schedule_auto", lambda *args: threads.append(schedule(*args)))
    g.call(4, "messages", {"content": "没有结构化回复时仍可发言"}, 201)
    threads[0].join(5)
    assert not g.view()["suggestions"] and model.raw not in caplog.text
    monkeypatch.setattr(bk, "schedule_auto", lambda *args: 1 / 0)
    g.call(4, "messages", {"content": "调度异常时也可发言"}, 201)
    assert len(g.call(4, "messages")["data"]) == 2


def test_malformed_or_disabled_analysis_never_saves(table, model, monkeypatch):
    g = table
    g.book(3, {"action": "analyze_suggestions"}, header=4, expected=403)
    g.action(1, "analyze_suggestions", 403)
    g.action(4, "analyze_suggestions", 403)
    assert not model.calls
    for bad in ("私密错误", "[]", '{"summary":"ok","items":"bad"}', '{"summary":"ok","items":[NaN]}',
                json.dumps({"summary": "overflow", "items": [{}] * 25}),
                '{"summary":"a","summary":"b","items":[]}', '{"summary":"ok","items":[],"action":"hp"}',
                "x" * 32001):
        model.raw = bad
        response = g.action(3, "analyze_suggestions", 502)
        assert bad not in str(response)
    model.raw = ""
    g.action(2, "analyze_suggestions", 502)
    assert load_room_usage(g.directory)["sources"]["kp_bookkeeper"]["requests"] == len(model.calls)
    model.pause = lambda: (_ for _ in ()).throw(RuntimeError("上游异常保密"))
    assert "上游异常保密" not in str(g.action(3, "analyze_suggestions", 502))
    monkeypatch.setattr(advisor.chat_helpers, "_load_enabled_platform", lambda *a: (None, None))
    assert g.action(3, "analyze_suggestions", 503)["error"] == "bookkeeper_unavailable"
    assert not g.view()["suggestions"] and not g.events


@pytest.mark.parametrize("change", ["epoch", "archive", "step_down", "disabled", "release", "rebind"])
def test_discard_late_analysis_and_roomwide_busy(table, model, change):
    g = table
    model.items = [dict(kind="hp", user_id=4, delta=-1, reason="检定")]
    started, release = Event(), Event()

    def slow():
        started.set()
        assert release.wait(5)
    model.pause = slow
    with ThreadPoolExecutor(max_workers=1) as pool:
        response = pool.submit(_other_session, g, 2, "analyze_suggestions")
        try:
            assert started.wait(5)
            assert g.action(3, "analyze_suggestions", 409)["error"] == "bookkeeper_busy"
            if change == "step_down":
                g.call(2, "kp/step-down", {})
            elif change == "release":
                g.call(3, "kp/release-to-ai", {})
            elif change == "rebind":
                members = g.read()["members"]
                members[3]["character_card"]["id"] = "new"
                g.write(members=members)
            else:
                g.write(**{"epoch": dict(dialogue_epoch="new"), "archive": dict(archived=True),
                           "disabled": dict(ai_kp_enabled=False)}[change])
        finally:
            release.set()
        assert response.result(timeout=5).status_code in (403, 409)
    assert not bk._RUNNING
    assert "仅守密人记账摘要" not in str(AgentRequestContext(room_dir=g.directory).room_state())
    if (g.directory / "state.json").exists():
        assert not g.state().get("keeper_extensions", {}).get("suggestions")
    assert load_room_usage(g.directory)["sources"]["kp_bookkeeper"]["requests"] == 1


def test_card_limit_rebind_and_rewind(table, model):
    g = table
    item = dict(kind="hp", user_id=4, delta=-3)
    first = _propose(g, model, item)
    node = g.call(1, "nodes", {}, 201)["data"]
    for _ in range(20):
        g.action(3, "analyze_suggestions")
    cards = g.view()["suggestions"]
    assert len(cards) == 20 and first["id"] not in {c["id"] for c in cards}
    g.action(3, "dismiss_suggestion", 404, suggestion_id=first["id"])
    members = g.read()["members"]
    members[3]["character_card"]["id"] = "5"
    g.write(members=members)
    g.action(3, "apply_suggestions", 409, **_choose(cards[-1]))
    g.call(1, "nodes/"+node["filename"]+"/restore", {})
    assert not g.view()["suggestions"]
    for action in ("apply_suggestions", "dismiss_suggestion"):
        g.action(3, action, 409, **_choose(cards[-1]))
    _propose(g, model, item)
    assert len(g.view()["suggestions"]) == 1


def test_suggestions_excluded_from_all_public_surfaces(table, model):
    g = table
    g.call(4, "messages", {"content": "我推开门"}, 201)
    card = _propose(g, model, dict(kind="flag", id="open", value=True))
    node = g.call(1, "nodes", {}, 201)["data"]
    surfaces = [node, g.call(4, "nodes/"+node["filename"]), (g.directory / "nodes" / node["filename"]).read_text(),
                g.call(4, "messages"), g.personal(1), g.personal(4), g.call(4, "/api/rooms/r-1"),
                AgentRequestContext(room_dir=g.directory).room_state(),
                build_document(g.directory, {}, data_dir=g.tmp_path, viewer_id=4, is_kp=False)]
    g.call(3, "kp/release-to-ai", {})
    surfaces.append(json.loads((g.tmp_path / "history/room-r-1-kp.json").read_text()))
    g.call(1, "archive", {})
    surfaces.append(json.loads((g.tmp_path / "room-archives/r-1.json").read_text()))
    for surface in surfaces:
        assert not any(key in str(surface) for key in ("仅守密人记账摘要", "幕后记账理由", card["id"]))


ROOM_MEDIA = "/api/immersive/rooms/r-1/"


@pytest.fixture
def media(table, monkeypatch):
    from test_voice_markup import _write_site_config
    from trpg_server.immersive import broadcast, illustration
    from trpg_server.voice import events
    g = table
    g.configure = lambda **opts: _write_site_config(g.tmp_path, **opts)
    g.configure(enabled=True, music_enabled=True, illustration_enabled=True, illustration_provider="procedural",
                voice_enabled=True, voice_engine="system", audio_blocks_allowed="ambient,procedural,off")
    g.cues = []
    monkeypatch.setattr(illustration, "IMAGE_CACHE_DIR", g.tmp_path / "images")
    monkeypatch.setattr(illustration, "USAGE_PATH", g.tmp_path / "image-usage.json")
    monkeypatch.setattr(events, "EVENTS_PATH", g.tmp_path / "voice-events.jsonl")
    monkeypatch.setattr(broadcast, "_BROADCASTER", lambda event, body, users: g.cues.append((event, body, users)))
    g.speak = lambda text="窗外传来敲门声。": g.call(3, "messages", {"type": "kp", "content": text}, 201)["data"]
    return g


def test_music_ambient_and_reconnect_permissions(media):
    from trpg_server.immersive import music
    g = media
    g.graph()
    for uid in (1, 2, 3, 4):
        state = g.call(uid, ROOM_MEDIA+"state")["data"]
        assert state["can_manage"] == (uid in (2, 3))
    g.call(3, ROOM_MEDIA+"state", header=2, expected=403)
    for endpoint in ("music", "illustration", "music/external/search"):
        for uid in (4, 1):
            g.call(uid, ROOM_MEDIA+endpoint, {}, 403)
        g.call(2, ROOM_MEDIA+endpoint, {}, 403, header=3)
    assert not g.cues
    plan = g.action(2, "ambience_music", mood="悬疑 雨夜 私人提示")["result"]
    assert plan["profile"] == "suspense" and plan["scene"] == "雨声"
    assert g.cues[0][0] == "immersive_music" and g.cues[0][1]["room_id"] == "r-1" and g.cues[0][2] is None
    assert "私人提示" not in str(g.cues)
    score = music.load_state(g.directory)
    g.action(3, "ambience_music", mode="ambient", mood="火焰")
    assert g.cues[-1][1]["kind"] == "ambient"
    latest = music.load_state(g.directory)
    assert latest.pop("ambient_plan")["scene"] == "火焰" and latest == score
    assert g.call(4, ROOM_MEDIA+"state")["data"]["ambient_plan"]["scene"] == "火焰"
    assert g.call(2, ROOM_MEDIA+"music", {"profile": "unease"})["data"]["profile"] == "unease"
    assert g.call(4, ROOM_MEDIA+"state")["data"]["ambient_plan"] is None
    g.action(2, "ambience_music", 400, mode="unknown")
    g.call(3, ROOM_MEDIA+"music", {"profile": "fake"}, 400)
    g.write(house_rules={"immersive_audio_blocks": ["procedural"]})
    g.action(3, "ambience_music", 403, mode="ambient")
    g.write(house_rules={"immersive_audio_blocks": ["ambient", "off"]})
    g.action(2, "ambience_music", 403)
    g.action(3, "ambience_music", mode="ambient")


def test_illustration_commit_cache_and_public_projection(media, monkeypatch):
    from test_narrative_runtime import _bundle
    from trpg_server.agents.narrative.store import save_bundle
    from trpg_server.immersive import illustration, service
    g = media
    g.graph()
    bundle = _bundle()
    bundle.node("room_hall").kp_notes = "秘密幕后附注"
    save_bundle(g.tmp_path / "scenarios/s1", bundle)
    generate = service.generate_now
    seen = []

    def inspect(**kwargs):
        assert not room_clock._held_paths()
        seen.append(kwargs["prompt_override"])
        return generate(**kwargs)
    monkeypatch.setattr(service, "generate_now", inspect)
    one = g.action(3, "ambience_illustration")["result"]
    assert one["provider"] == "procedural" and one["scene"] == "门厅" and one["status"] == "ready"
    assert "提灯" in seen[0] and "秘密幕后附注" not in seen[0]
    assert (g.tmp_path / "images" / one["filename"]).exists()
    two = g.action(2, "ambience_illustration")["result"]
    assert two["cache_hit"] and two["reuse_source"] == "room"
    custom = g.action(2, "ambience_illustration", prompt="内部画面提示：薄雾中的古堡")["result"]
    assert "薄雾中的古堡" in seen[-1] and not custom.get("cache_hit")
    assert "内部画面提示" not in str(g.cues) and "秘密幕后附注" not in str(g.cues)
    assert len(illustration.history_for_room(g.directory)) == 3
    assert len(g.cues) == 3 and all(n == "immersive_illustration" and d["room_id"] == "r-1" for n,d,_ in g.cues)
    g.call(2, ROOM_MEDIA+"illustration", dict(scene="公开广场", turn=5))
    assert g.call(4, ROOM_MEDIA+"history")["data"]["illustration"]["history"][-1]["turn"] == 5


def test_voice_message_public_only_and_reusable(media):
    from trpg_server.voice.config import load_room_voice
    g = media
    msg = g.call(3, "messages", dict(content="窗外传来敲门声。", type="kp",
                 metadata={"voice": {"playable": True}, "voice_segments": ["伪造"]}), 201)["data"]
    assert "voice" not in msg["metadata"] and "voice_segments" not in msg["metadata"]
    player = g.call(4, "messages", dict(content="普通玩家"), 201)["data"]
    secret = g.call(2, "messages", dict(content="个人内容", type="kp", metadata={"revealed_to": ["4"]}), 201)["data"]
    assert g.view()["ambience"]["message_id"] == msg["id"]
    for key in ("other-room", player["id"], secret["id"]):
        g.action(3, "voice_message", 404, message_id=key)
    assert not g.action(2, "voice_message", message_id=msg["id"])["result"]["reused"]
    assert g.action(3, "voice_message", message_id=msg["id"])["result"]["reused"]
    assert load_room_voice(g.directory)["usage"]["count"] == 1
    rows = g.call(4, "messages")["data"]
    assert len(rows) == 3 and rows[0]["content"] == msg["content"]
    voice = rows[0]["metadata"]["voice"]
    assert voice["message_id"] == msg["id"] and voice["room_id"] == "r-1" and voice["engine"] == "system"
    assert voice["playable"] and voice["segments"][0]["text"] == msg["content"]
    assert ("room_messages_changed", {"room_id": "r-1", "message_id": msg["id"]}, "r-1") in g.events
    assert g.view(2)["ambience"]["voiced"] and "voice" not in rows[2]["metadata"]
    g.configure(voice_room_hourly_cap=1)
    other = g.speak("下一个场景")
    assert g.action(3, "voice_message", 409, message_id=other["id"])["error"] == "voice_quota"


@pytest.mark.parametrize("action", ["analyze_suggestions", "apply_suggestions", "dismiss_suggestion",
                                    "ambience_music", "ambience_illustration", "voice_message"])
def test_permissions_and_read_only_before_any_work(media, model, action):
    g = media
    g.action(1, action, 403)
    g.action(4, action, 403)
    g.book(2, {"action": action}, expected=403, header=3)
    g.write(archived=True)
    assert g.action(3, action, 409)["error"] == "room_archived"
    g.write(archived=False, room_mode="manual", ai_kp_enabled=False)
    assert g.action(2, action, 409)["error"] == "ai_disabled"
    assert not model.calls and not g.cues and not g.events


@pytest.mark.parametrize("disabled", ["site", "room", "feature"])
def test_immersive_settings_only_tighten_and_legacy_paths(media, disabled):
    g = media
    msg = g.speak()
    if disabled == "site":
        g.configure(enabled=False)
    if disabled == "feature":
        g.configure(voice_enabled=False, illustration_enabled=False, music_enabled=False)
    allowed = disabled != "room"
    g.write(house_rules=dict(core=dict(immersive_music_enabled=allowed, immersive_illustration_enabled=allowed,
                                       voice_enabled=allowed), by_ruleset={}))
    caps = g.view()["ambience"]
    assert not any(caps[name] for name in ("music", "ambient", "illustration", "voice"))
    g.action(3, "ambience_music", 403)
    g.action(2, "ambience_music", 403, mode="ambient")
    g.action(2, "ambience_illustration", 403)
    g.action(3, "voice_message", 403, message_id=msg["id"])
    for endpoint in ("music", "illustration"):
        g.call(3, ROOM_MEDIA+endpoint, {}, 403)
    for error, change in [("room_archived", dict(archived=True)), ("ai_disabled", dict(archived=False, ai_kp_enabled=False))]:
        g.write(**change)
        assert not g.call(2, ROOM_MEDIA+"state")["data"]["can_manage"]
        for endpoint in ("music", "illustration", "music/external/search"):
            assert g.call(3, ROOM_MEDIA+endpoint, {}, 409)["error"] == error
        assert g.call(4, "/api/voice/synthesize", {"room_id": "r-1", "text": "测试"}, 409)["error"] == error
    assert not g.cues


@pytest.mark.parametrize("action", ["voice_message", "ambience_illustration"])
@pytest.mark.parametrize("change", ["archive", "restore", "step_down", "disabled"])
def test_late_media_never_publishes_or_changes_room(media, monkeypatch, action, change):
    from trpg_server.immersive import illustration, service
    from trpg_server.voice import director
    from trpg_server.voice.config import load_room_voice
    g = media
    msg = g.speak()
    node = g.call(1, "nodes", {}, 201)["data"]
    started, release = Event(), Event()
    obj, method = (director, "prepare_voice") if action == "voice_message" else (service, "generate_now")
    original = getattr(obj, method)

    def hold(*args, **kwargs):
        assert not room_clock._held_paths()
        result = original(*args, **kwargs)
        started.set()
        assert release.wait(5)
        return result
    monkeypatch.setattr(obj, method, hold)
    with ThreadPoolExecutor(max_workers=1) as pool:
        response = pool.submit(_other_session, g, 2, action, message_id=msg["id"])
        try:
            assert started.wait(5)
            if change == "archive":
                g.write(archived=True)
            elif change == "restore":
                g.call(1, "nodes/"+node["filename"]+"/restore", {})
            elif change == "step_down":
                g.call(2, "kp/step-down", {})
            else:
                g.configure(enabled=False)
            g.events.clear()
        finally:
            release.set()
        assert response.result(timeout=5).status_code in (403, 409)
    assert not g.cues and not g.events
    assert not illustration.history_for_room(g.directory) and not load_room_voice(g.directory)["usage"]
    assert "voice" not in g.call(4, "messages")["data"][0]["metadata"]


def test_partial_batch_receipts_and_revalidation(table, model):
    from test_narrative_runtime import _bundle
    from trpg_server.agents.narrative.store import save_bundle

    g = table
    g.graph()
    card = _propose(g, model, dict(kind="hp", user_id=4, delta=-3),
                    dict(kind="item", user_id=4, name="船票", delta=-1),
                    dict(kind="flag", id="aboard", value=True),
                    dict(kind="reveal", id="clue_blood"), dict(kind="reveal", id="room_hall/obj_lamp"))
    assert len(card["items"]) == 5
    result = g.action(2, "apply_suggestions", **_choose(card, "hp", "item", "flag"))
    assert result["applied"] == 1 and result["remaining"] == 2
    assert "aboard" not in g.book(2)["world"]["flags"]
    g.action(3, "item", user_id=4, name="船票", delta=1)
    assert g.action(3, "apply_suggestions", **_choose(card, "hp", "item", "flag"))["applied"] == 2
    assert g.read()["members"][3]["character_state"]["current_hp"] == 47
    assert g.book(2)["world"]["flags"]["aboard"] is True
    bundle = _bundle()
    bundle.node("clue_blood").visibility = "kp_only"
    bundle.node("room_hall").objects[0]["visibility"] = "kp_only"
    save_bundle(g.tmp_path / "scenarios/s1", bundle)
    for row in card["items"][-2:]:
        result = g.action(3, "apply_suggestions", 409, suggestion_id=card["id"], item_ids=[row["id"]])
        assert result["error"] == "suggestion_stale"
    assert all(i["status"] == "pending" for i in g.view()["suggestions"][-1]["items"][-2:])
    assert not g.personal(4)["discoveries"]


def test_inactive_targets_and_disabled_mode_change(table, model):
    g = table
    members = g.read()["members"]
    members[3]["is_spectator"] = True
    g.write(members=members)
    card = _propose(g, model, dict(kind="hp", user_id=4, delta=-5),
                    dict(kind="check_hint", user_id="4", skill="侦查", difficulty="hard"))
    assert not card["items"] and card["status"] == "empty"
    assert "调查员4" not in str(model.calls[0])
    g.write(archived=True)
    assert _rule(g, "after_player", 409)["error"] == "room_archived"


def test_scenario_picture_reuse_and_safe_provider_fallback(media, monkeypatch, caplog):
    from trpg_server.immersive import illustration, scenario_cache

    g = media
    g.graph()
    g.configure(illustration_scenario_prefer=True)
    image = b'<svg xmlns="http://www.w3.org/2000/svg"><title>scene</title></svg>'
    stored, reason, _ = scenario_cache.store(
        "s1", fingerprint=scenario_cache.scene_fingerprint("门厅", "daily", "medium"),
        platform="procedural", model="svg-v1", size="1280x720", content=image, suffix="svg",
        scene="门厅", profile="daily", intensity="medium", settings={}, scenarios_dir=g.tmp_path/"scenarios")
    assert stored, reason
    result = g.action(2, "ambience_illustration", profile="daily", intensity="medium")["result"]
    assert result["reuse_source"] == "scenario" and result["cache_hit"]
    assert (g.tmp_path / "images" / result["filename"]).read_bytes() == image
    g.configure(illustration_provider="platform")
    monkeypatch.setattr(illustration.image_platforms, "resolve_platform",
                        lambda *_: {"id": "stub", "model": "image", "size": "1280x720"})
    monkeypatch.setattr(illustration, "reserve_external", lambda *_: (True, ""))

    def unavailable(prompt, *args, **kwargs):
        assert not room_clock._held_paths()
        raise RuntimeError("密钥泄露测试 " + prompt)
    monkeypatch.setattr(illustration, "_generate_external", unavailable)
    result = g.action(3, "ambience_illustration", prompt="勿公开的画面草稿")["result"]
    assert result["degraded"] and result["error"] == "illustration_fallback"
    output = str([result, g.cues, illustration.history_for_room(g.directory), caplog.text])
    assert "密钥泄露测试" not in output and "勿公开的画面草稿" not in output


def test_player_can_synthesize_public_kp_line_once(media, monkeypatch):
    from unittest.mock import MagicMock
    from trpg_server.routes import voice
    from trpg_server.voice import bailian

    g = media
    g.configure(voice_engine="cloud", voice_engine_allowed="system,cloud", voice_local_enabled=False)
    monkeypatch.setattr(voice, "_SYNTH_WINDOW", {})
    monkeypatch.setattr(bailian, "credentials", lambda: dict(
        model=bailian.FLASH, voice=bailian.FLASH_VOICE, key="dummy", workspace="ws"))
    monkeypatch.delenv("VEIL_VOICE_MP3", raising=False)
    post = MagicMock()
    post.return_value.status_code = 200
    post.return_value.__enter__.return_value.iter_lines.return_value = [
        b'data:{"output":{"audio":{"data":"AQACAA=="}}}', b'data:{"output":{"finish_reason":"stop"}}']
    monkeypatch.setattr(bailian.requests, "post", post)
    msg = g.speak("门厅渐渐暗了下来。")
    g.action(2, "voice_message", message_id=msg["id"])
    segment = g.call(4, "messages")["data"][0]["metadata"]["voice"]["segments"][0]
    payload = {key: segment[key] for key in ("text", "profile_id", "narration_ticket")}
    assert not post.called
    for expected in ("miss", "hit"):
        res = g.client.post("/api/voice/synthesize", json=dict(room_id="r-1", **payload),
                            headers={"X-CSRF-Token": "csrf"}, environ_base={"REMOTE_ADDR": "192.0.2.1"})
        assert res.status_code == 200 and res.data.startswith(b"RIFF")
        assert res.headers["X-Voice-Cache"] == expected
    assert post.call_count == 1


@pytest.mark.parametrize("width", [1440, 390])
def test_p3_keeper_browser(tmp_path, width):
    run_keeper_browser(tmp_path, "human_kp_p3_ui.html", width,
                       ("immersive/voice.js", "immersive/illustration.js", "immersive/index.js"))
