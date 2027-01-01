"""长团中触发附件和补发开场不能截短聊天，也不能覆盖同期写入。"""
from types import SimpleNamespace

import pytest

from trpg_server import narrative_admin as admin
from trpg_server.json_store import read_json, write_json_atomic
from trpg_server.room_ops import storage
from trpg_server.routes import chat_helpers as chat


@pytest.fixture
def long_room(tmp_path):
    directory = tmp_path / "demo"
    info = {"id": "demo", "name": "演练", "scenario_id": 42, "scenario_version": "1"}
    write_json_atomic(directory / "info.json", info)
    rows = [dict(id=str(i), type="player", content=f"记录第{i}行") for i in range(321)]
    storage._write_messages(directory, rows)
    return directory, info, rows


def persisted(room, delivered):
    assert all(row["persisted_room_id"] == room.name for row in delivered)
    return [{k: v for k, v in row.items() if k != "persisted_room_id"} for row in delivered]


def test_structured_trigger_keeps_history_and_late_messages(long_room, monkeypatch):
    room, info, rows = long_room
    trigger = dict(text="来信", attachments=[dict(resourceRef=dict(content="测试线索"))])
    monkeypatch.setattr(chat, "find_trigger_definition", lambda *_: trigger)
    appended = dict(id="late", type="player", content="另一位玩家的发言")

    def validate(key, *args, **kwargs):
        if key == "ok":
            storage.append_message(room, appended)
        return {"ok": key == "ok"}

    monkeypatch.setattr(chat, "validate_trigger", validate)
    result = chat._deliver_structured_triggers(room, info, {}, [{"trigger_id": "no"}, {"trigger_id": "ok"}])
    assert len(result) == 1
    assert [r["content"] for r in result] == ["测试线索"]
    assert storage._read_messages(room) == rows + [appended] + persisted(room, result)
    assert result[0].get("id")
    assert read_json(room / "state.json")["triggeredFiles"] == ["ok"]


def test_no_trigger_does_not_read_messages(long_room, monkeypatch):
    room, info, rows = long_room
    read = chat.read_json
    def check(path, *args, **kwargs):
        assert path.name != "messages.json"
        return read(path, *args, **kwargs)
    monkeypatch.setattr(chat, "read_json", check)
    assert chat._deliver_structured_triggers(room, info, {}, []) == []
    assert storage._read_messages(room) == rows


@pytest.mark.parametrize("kind", ["repair", "publish", "dry-run"])
def test_opening_appends_to_current_room_without_overwriting_history(long_room, monkeypatch, kind):
    room, info, rows = long_room
    monkeypatch.setattr(admin, "load_scenario_by_id", lambda *_: (room, {}))
    monkeypatch.setattr(admin, "scenario_dir_for_descriptor", lambda *_: room)
    monkeypatch.setattr(admin, "load_bundle", lambda *_: object())
    def produce(*, force_intro):
        assert force_intro == (kind == "repair")
        write_json_atomic(room / "info.json", dict(info, name="新房名"))
        return [dict(type="kp", content="开场"), dict(type="trigger", content="线索")]
    plan = SimpleNamespace(messages=produce, to_dict=lambda: {})
    monkeypatch.setattr(admin, "plan_scenario", lambda *a, **kw: plan)
    monkeypatch.setattr(admin, "begin_scenario", lambda *a, **kw: plan)
    ok, _ = admin._opening_command(["demo"], room.parent, room.parent, {kind, "yes", "json"}, None)
    assert ok
    stored = storage._read_messages(room)
    if kind == "dry-run":
        assert stored == rows
        assert read_json(room / "info.json") == info
    else:
        assert stored[:-2] == rows
        assert [r["content"] for r in stored[-2:]] == ["开场", "线索"]
        assert len({r["id"] for r in stored}) == len(rows) + 2
        latest = read_json(room / "info.json")
        assert latest["name"] == "新房名"
        assert latest["scenario_started_by"] == "console"



@pytest.mark.parametrize("kind", ["repair", "publish"])
def test_opening_keeps_state_on_invalid_history(long_room, monkeypatch, kind):
    room, info, rows = long_room
    write_json_atomic(room / "messages.json", {"legacy": rows})
    write_json_atomic(room / "state.json", {"turn": 17})
    original = {p: p.read_bytes() for p in room.iterdir() if p.is_file()}
    monkeypatch.setattr(admin, "load_scenario_by_id", lambda *_: (room, {}))
    monkeypatch.setattr(admin, "scenario_dir_for_descriptor", lambda *_: room)
    monkeypatch.setattr(admin, "load_bundle", lambda *_: object())
    monkeypatch.setattr(admin, "begin_scenario", lambda *a, **kw: pytest.fail("invalid history reset"))
    monkeypatch.setattr(admin, "plan_scenario", lambda *a, **kw: pytest.fail("invalid history plan"))
    ok, reason = admin._opening_command(["demo"], room.parent, room.parent, {kind, "yes"}, None)
    assert not ok and "房间消息" in reason
    assert original == {p: p.read_bytes() for p in room.iterdir() if p.is_file()}


@pytest.mark.parametrize("key,value", [("scenario_version", "2"), ("scenario_id", 7)])
def test_opening_does_not_reset_new_binding(long_room, monkeypatch, key, value):
    room, info, rows = long_room
    monkeypatch.setattr(admin, "load_scenario_by_id", lambda *_: (room, {}))
    monkeypatch.setattr(admin, "scenario_dir_for_descriptor", lambda *_: room)
    monkeypatch.setattr(admin, "load_bundle", lambda *_: object())
    monkeypatch.setattr(admin, "begin_scenario", lambda *a, **kw: pytest.fail("stale opening reset"))
    def confirm(prompt):
        write_json_atomic(room / "info.json", {**info, key: value})
        return True
    ok, message = admin._opening_command(["demo"], room.parent, room.parent, {"publish"}, confirm)
    assert not ok and "已更改" in message
    assert storage._read_messages(room) == rows
    assert read_json(room / "info.json")[key] == value

@pytest.mark.parametrize("clear", [False, True])
def test_agent_writes_check_manager_inside_same_lock(long_room, monkeypatch, clear):
    from trpg_server.site_agent_tools import rooms
    from trpg_server.room_clock import LOCK_FILENAME
    room, info, rows = long_room
    actor = SimpleNamespace(is_admin=False, user_id=1, username="test")
    context = SimpleNamespace(room_dir=lambda: room, room_id="demo")
    monkeypatch.setattr(rooms, "log_room_event", lambda *a, **kw: None)
    monkeypatch.setattr(rooms, "_emit_messages_changed", lambda *a: None)
    original = rooms.write_json_atomic
    writes = []
    def guarded(path, value):
        assert (room / LOCK_FILENAME).is_file()
        original(path, value)
        writes.append(path.name)
    monkeypatch.setattr(rooms, "write_json_atomic", guarded)
    apply = rooms.apply_clear_messages if clear else rooms.apply_delete_message
    assert not apply(actor, {"message_id": "5"}, context).ok
    assert not writes and storage._read_messages(room) == rows
    write_json_atomic(room / "info.json", dict(info, creator_id=1))
    assert apply(actor, {"message_id": "5"}, context).ok
    assert writes == (["messages.json", "autosave.json"] if clear else ["messages.json"])
    assert storage._read_messages(room) == ([] if clear else rows[:5]+rows[6:])


def trigger_scenario(repeatable=False):
    return {"id":42, "scenario_version":"1", "trigger_cards":[
        {"id": "clue", "scriptId":42, "scriptVersion":"1", "text":"来信",
         "attachments":[{"resourceRef":{"content":"线索"}, "repeatable":repeatable}]}
    ]}


@pytest.mark.parametrize("changes", [{"scenario_id": 43}, {"scenario_version": "2"}, {"id": "new"}])
def test_stale_model_reply_never_publishes_to_new_binding(long_room, changes):
    room, info, rows = long_room
    write_json_atomic(room / "info.json", {**info, **changes})
    assert chat._deliver_structured_triggers(room, info, trigger_scenario(), [{"trigger_id":"clue"}]) == []
    assert not (room / "state.json").exists() and storage._read_messages(room) == rows


@pytest.mark.parametrize("failure", ["message", "state"])
def test_structured_delivery_retries_after_write_error(long_room, monkeypatch, failure):
    from trpg_server import json_store
    room, info, rows = long_room
    target = "messages.json" if failure == "message" else "state.json"
    state = {"triggeredFiles":["prior"], "unrelated":{"a":1}}
    write_json_atomic(room / "state.json", state)
    real = json_store.replace_with_retry
    def fail(temp, path):
        if path.name == target:
            raise OSError("synthetic storage failure")
        real(temp, path)
    send = lambda: chat._deliver_structured_triggers(room, info, trigger_scenario(), [{"trigger_id":"clue"}]*2)
    with monkeypatch.context() as patch:
        patch.setattr(json_store, "replace_with_retry", fail)
        with pytest.raises(OSError):
            send()
    assert read_json(room / "state.json") == state
    assert storage._read_messages(room) == rows
    sent = send()
    assert len(sent) == 1 and sent[0]["content"] == "线索"
    assert send() == []
    assert storage._read_messages(room) == rows + persisted(room, sent)
    final = read_json(room / "state.json")
    assert final["triggeredFiles"] == ["prior", "clue"]
    assert len(final["triggerHistory"]) == 1 and final["unrelated"] == {"a":1}


def test_repeatable_and_hidden_legacy_triggers(long_room):
    room, info, rows = long_room
    scenario = trigger_scenario(True)
    scenario["scenes"] = [{"id":"scene", "triggers":[{"id":"secret", "visibility":"kp_only", "content":"不公开"}]}]
    sent = chat._deliver_structured_triggers(room, info, scenario, [{"trigger_id":key} for key in ("clue","secret","clue")])
    assert [r["content"] for r in sent] == ["线索","线索"]
    assert storage._read_messages(room) == rows + persisted(room, sent)


@pytest.mark.parametrize("library", ["card", "attachment", "scene"])
@pytest.mark.parametrize("private", [False, True])
def test_model_ids_are_not_authorization_but_valid_tools_still_deliver(long_room, library, private):
    from trpg_server.agents.context import AgentRequestContext
    from trpg_server.agents.tools.room import _summarize_scenario
    from trpg_server.agents.tools.trigger import reveal_scenario_trigger

    room, info, rows = long_room
    scenario = trigger_scenario()
    card = scenario["trigger_cards"][0]
    visibility = "kp_only" if private else "player_visible"
    if library == "scene":
        scenario.pop("trigger_cards")
        scenario["modules"] = [dict(id="hall", module_type="scene", triggers=[
            dict(id="clue", condition="侦察检定成功", visibility=visibility, content="线索")])]
    elif library == "attachment":
        card["attachments"][0]["visibility"] = visibility
    else:
        card["visibility"] = visibility
    root = room.parent / "scenarios"
    write_json_atomic(root / "scenario-record.json", scenario)
    context = AgentRequestContext(room_id=room.name, room_dir=room, scenarios_dir=root)
    # 模型输出编号不能替代工具检定，摘要也不应携带隐藏资料正文。
    summary = _summarize_scenario(scenario, info)
    assert "线索" not in str(summary)
    assert chat._deliver_structured_triggers(room, info, summary, [{"trigger_id":"clue"}]) == []
    assert storage._read_messages(room) == rows
    request = dict(trigger_id="clue", condition_met=True)
    if library == "scene":
        result = reveal_scenario_trigger(request, context)
        assert "direct_message" not in result
    context.tool_state["last_check"] = {"name":"侦察", "success":True}
    result = reveal_scenario_trigger(request, context)
    if private:
        assert "direct_message" not in result and "线索" not in str(result)
        assert "visibility_denied" in str(result)
    else:
        assert "线索" in result["direct_message"]["content"]


@pytest.mark.parametrize("flow", ["standalone", "combined"])
@pytest.mark.parametrize(("condition", "actual", "declared", "ok"), [
    ("侦察检定成功", "游泳", None, False),
    ("侦察检定成功", "游泳", "游泳", False),
    ("侦察检定成功", "游泳", "侦察", False),
    ("侦查成功", "游泳", None, False),
    ("侦察成功", "", None, False),
    ("侦查成功", "侦察", None, True),
    ("侦察检定成功", "侦查", "侦察", True),
    ("侦察或聆听检定成功", "聆听", None, True),
    ("侦察和聆听检定成功", "聆听", None, False),
    ("力量检定成功", "游泳", None, False),
    ("力量检定成功", "STR", None, True),
    ("检定成功", "游泳", None, True),
    ("start check", "聆听", None, True),
    ("聆听检定", "listen", None, True),
    ("侦察检定", "spothidden", None, True),
])
def test_author_check_not_replaced_by_model(long_room, flow, condition, actual, declared, ok):
    from trpg_server.agents.context import AgentRequestContext
    from trpg_server.agents.tools.trigger import reveal_scenario_trigger
    from trpg_server.agents.tools.dice import _attach_trigger_reveal
    room, _, _ = long_room
    root = room.parent / "scenarios"
    spec = dict(id="trial", condition=condition, content="受保护的线索")
    module = dict(id="hall", module_type="scene", triggers=[spec])
    write_json_atomic(root / "scenario-record.json", dict(id=42, scenario_version="1",
                                                          ruleset_id="coc7", modules=[module]))
    ctx = AgentRequestContext(room_id=room.name, room_dir=room, scenarios_dir=root)
    evidence = {"skill":actual, "success":True, "roll":12}
    args = dict(trigger_id="trial", condition_met=True, check_name=declared)
    if flow == "combined":
        result = _attach_trigger_reveal(evidence, args, ctx)
        assert result["roll"] == 12 and result["success"] is True
    else:
        ctx.tool_state["last_check"] = evidence
        result = reveal_scenario_trigger(args, ctx)
    assert ("direct_message" in result) is ok, result
    assert ("受保护的线索" in str(result)) is ok
