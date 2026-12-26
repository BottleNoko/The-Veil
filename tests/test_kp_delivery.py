"""The HTTP sender may go offline before forwarding tool messages or KP's reply."""
from types import SimpleNamespace

import pytest

from test_hint_guard import _reset_response_caches
from test_kp_reply_quotes import MESSAGES, room, say
from trpg_server.agents import turn_pipeline
from trpg_server.room_ops.storage import mutate_messages


def request(source, **extra):
    return dict(room_id="r-1", content=source["content"], ai_request_id="ai-123456-demo",
                source_ids=[source["id"]], publish_reply=True) | extra


def post_fixture(room, monkeypatch):
    def complete(**kwargs):
        room.calls.append(kwargs["base_payload"]["messages"])
        return turn_pipeline.AgentCompletionResult(
            content="你听见门口有人停住了。", token_count=77, prompt_token_count=70, completion_token_count=7,
            tool_messages=[{"type": "dice", "content": "潜行失败", "metadata": {"check_type": "room"}}])
    monkeypatch.setattr(turn_pipeline, "run_agent_completion", complete)
    monkeypatch.setattr(turn_pipeline, "prepare_voice", lambda *a, **k: {"voice": {"segments": ["line"]}})


def test_offline_sender_does_not_delay_another_investigator_or_duplicate_on_retry(room, monkeypatch):
    post_fixture(room, monkeypatch)
    events = []
    monkeypatch.setitem(room.a.application.extensions, "socketio", SimpleNamespace(
        emit=lambda *args, **kwargs: events.append((args, kwargs))))
    source = say(room.a, "我悄悄跟上去。")
    original = request(source)
    result = room.a.post("/api/chat", json=original)
    assert result.status_code == 200, result.json
    # No client-side save, resume or socket emission. A second user already sees the ordered pair.
    messages = room.b.get(MESSAGES).json["data"]
    posted = result.json["posted_messages"]
    assert messages[-2:] == posted
    assert [m["type"] for m in posted] == ["dice", "kp"]
    assert posted[1]["metadata"]["voice_segments"] == ["line"]
    assert posted[1]["metadata"]["reply_quotes"][0]["id"] == source["id"]
    assert posted[1]["metadata"]["reply_to_name"] == "韩川"
    lookup = dict(room_id="r-1", ai_request_id=original["ai_request_id"], resume_only=True)
    assert room.b.post("/api/chat", json=lookup).status_code == 410
    for body in [lookup, original]:
        assert room.a.post("/api/chat", json=body).json["posted_messages"] == posted
    assert room.b.get(MESSAGES).json["data"] == messages and len(room.calls) == 1
    assert [(args[1]["message"]["id"], kw["room"]) for args, kw in events
            if args[0] == "new_message" and "message" in args[1]] == [(m["id"], "r-1") for m in posted]


@pytest.mark.parametrize("case", ["another_player", "tamper", "deleted", "restore", "remove_member"])
def test_publication_requires_the_original_valid_source_and_member(room, monkeypatch, case):
    from trpg_server import room_rules
    source = say(room.b if case == "another_player" else room.a, "我看向门口。")

    def complete(**kwargs):
        if case == "deleted":
            mutate_messages(room.directory, lambda _: [])
        if case in {"restore", "remove_member"}:
            info = room_rules.load_room_info(room.directory)
            if case == "restore":
                info["dialogue_epoch"] = "rewind"
            else:
                info["members"][0]["status"] = "removed"
            room_rules.save_room_info(room.directory, info)
        return turn_pipeline.AgentCompletionResult(content="不会发布的内容。")

    monkeypatch.setattr(turn_pipeline, "run_agent_completion", complete)
    body = request(source)
    if case == "tamper":
        body["content"] = "替换发言"
    result = room.a.post("/api/chat", json=body)
    assert result.status_code in (403, 409), result.json
    assert not any(m["type"] == "kp" for m in room.b.get(MESSAGES).json["data"])


def test_private_question_is_never_published(room):
    payload = {"template_id": "letter-1920", "title": "信件",
               "fields": {"salutation": "你好", "body": "不公开", "signature": "某人"}}
    created = room.a.post("/api/rooms/r-1/props", json=payload).json["data"]
    assert room.a.post(f"/api/rooms/r-1/props/{created['id']}/reveal", json={"to": [2]}).status_code == 200
    result = room.b.post("/api/chat", json=request(say(room.b, "字迹清晰吗？"), prop_id=created["id"]))
    assert result.status_code == 200 and "posted_messages" not in result.json
    assert not any(m["type"] == "kp" for m in room.a.get(MESSAGES).json["data"])


def test_replay_after_rewind_does_not_resurrect_old_reply(room, monkeypatch):
    from trpg_server import room_rules

    post_fixture(room, monkeypatch)
    source = say(room.a, "跟上去。")
    posted = room.a.post("/api/chat", json=request(source))
    assert posted.status_code == 200 and posted.json["posted_messages"]
    info = room_rules.load_room_info(room.directory)
    info["dialogue_epoch"] = "rewind"
    room_rules.save_room_info(room.directory, info)
    mutate_messages(room.directory, lambda _: [source])
    replay = room.a.post("/api/chat", json=request(source, resume_only=True))
    assert replay.status_code == 409 and "posted_messages" not in replay.json
    assert room.b.get(MESSAGES).json["data"] == [source] and len(room.calls) == 1


def test_old_clients_and_special_messages_retain_manual_delivery(room, monkeypatch):
    source = say(room.a, "留意窗边。")
    legacy = room.a.post("/api/chat", json=request(source, publish_reply=False))
    assert legacy.status_code == 200 and "posted_messages" not in legacy.json

    def complete(**kwargs):
        return turn_pipeline.AgentCompletionResult(content="这封信是一封旧信。",
                    direct_messages=[{"type":"trigger","content":"道具"}])

    monkeypatch.setattr(turn_pipeline, "run_agent_completion", complete)
    second = request(say(room.a, "我查看信件。"))
    second["ai_request_id"] += "2"
    special = room.a.post("/api/chat", json=second)
    assert special.status_code == 200 and "posted_messages" not in special.json
    assert not any(m["type"] == "kp" for m in room.b.get(MESSAGES).json["data"])
