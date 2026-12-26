"""Public KP quotes follow the authenticated turn, never the last room message."""
from types import SimpleNamespace

import pytest

from test_chat_turn_pipeline import _app, _login, _write_room
from test_hint_guard import _stub_pipeline
from trpg_server import room_rules
from trpg_server.agents import turn_pipeline
from trpg_server.room_ops.storage import mutate_messages
from trpg_server.security import USER_ROOM_MEMBERSHIP_KEY

MESSAGES = "/api/rooms/r-1/messages"


@pytest.fixture
def room(tmp_path, monkeypatch):
    _write_room(tmp_path)
    directory = tmp_path / "rooms/r-1"
    info = room_rules.load_room_info(directory)
    info["members"][0].update(avatar="", character_card={"id": "c1", "name": "韩川"})
    info["members"].append(dict(user_id=2, username="user2", avatar="", role="USER",
                                is_active=True, status="active", room_role="member",
                                character_card={"id": "c2", "name": "沈知还"}))
    room_rules.save_room_info(directory, info)
    app = _app(tmp_path)
    app.config["ACTIVE_SOCKET_SESSIONS"] = {"1": True, "2": True}
    app.config[USER_ROOM_MEMBERSHIP_KEY] = {"1": {"r-1"}, "2": {"r-1"}}
    clients = [app.test_client(), app.test_client()]
    for uid, client in enumerate(clients, 1):
        _login(client, uid, "tester" if uid == 1 else "user2", "ADMIN" if uid == 1 else "USER")
        client.environ_base["HTTP_X_CSRF_TOKEN"] = "csrf"
    _stub_pipeline(monkeypatch, "")
    calls = []

    def complete(**kwargs):
        calls.append(kwargs["base_payload"]["messages"])
        return turn_pipeline.AgentCompletionResult(content="走廊尽头有一盏灯。")

    monkeypatch.setattr(turn_pipeline, "run_agent_completion", complete)
    monkeypatch.setattr(turn_pipeline, "prepare_voice", lambda *args, **kwargs: {})
    return SimpleNamespace(a=clients[0], b=clients[1], calls=calls, directory=directory)


def say(client, text, *, collect=False, **meta):
    response = client.post(MESSAGES, json={
        "type": "player", "content": text, "collect_actions": collect,
        "sender_name": "冒名", "metadata": {"chat_target": "kp", "speaker_character": "冒名", **meta},
    })
    assert response.status_code == 201, response.json
    return response.json["data"]


def ask(client, text, ids, request_id="ai-123-abc", **extra):
    response = client.post("/api/chat", json={
        "room_id": "r-1", "content": text, "source_ids": ids, "ai_request_id": request_id, **extra,
    })
    assert response.status_code == 200, response.json
    assert response.json["success"]
    return response.json["content"]


def save(client, answer, request_id="ai-123-abc", *, kind="kp", expected=201):
    response = client.post(MESSAGES, json={
        "type": kind, "content": answer,
        "metadata": {"aiRequestId": request_id, "reply_to_name": "冒名",
                     "reply_quotes": [{"id": "fake", "excerpt": "伪造正文"}]},
    })
    assert response.status_code == expected, response.json
    return response.json.get("data")


def unquoted(message):
    assert "reply_quotes" not in message["metadata"]
    assert "reply_to_name" not in message["metadata"]


def test_interruption_resume_and_history_keep_exact_source(room):
    text = "我打开  门，\n查看里面。"
    first = say(room.a, text)
    say(room.b, "门外有人吗？")
    answer = ask(room.a, text, [first["id"]])
    last = say(room.b, "听听动静")
    # A reconnect sends no original prompt. A replay may not replace its sources.
    resumed = room.a.post("/api/chat", json={"room_id": "r-1", "ai_request_id": "ai-123-abc",
                                              "resume_only": True, "source_ids": [last["id"]]})
    assert resumed.json["content"] == answer
    assert ask(room.a, "另一条行动", [last["id"]]) == answer
    assert len(room.calls) == 1
    saved = save(room.a, answer)
    expected = [dict(id=first["id"], sender="tester", character="韩川", excerpt="我打开 门， 查看里面。")]
    assert saved["metadata"]["reply_quotes"] == expected
    assert saved["metadata"]["reply_to_name"] == "韩川"
    history = room.b.get(MESSAGES + "?message_limit=1").json["data"]["messages"]
    assert history == [saved]


def test_joint_actions_follow_server_order_not_client_order_or_names(room):
    first = say(room.a, "我去仓库", collect=True)
    extra = say(room.a, "我去仓库检查箱子", collect=True)
    second = say(room.b, "我跟韩川一起去", collect=True)
    path = f"/api/rooms/r-1/joint-turns/{second['joint_window']['id']}/{second['id']}"
    actions = room.b.post(path, json={"advance": True}).json["data"]["actions"]
    ids = [action["id"] for action in actions]
    assert ids == [first["id"], extra["id"], second["id"]]
    answer = ask(room.b, "客户端随意拼接的文本", ["fake"], joint_ids=ids, defer_narration=True)
    save(room.b, answer, expected=403)
    save(room.b, answer + "伪造", kind="ai_reply", expected=403)
    meta = save(room.b, answer, kind="ai_reply")["metadata"]
    save(room.b, answer, kind="ai_reply", expected=403)
    assert meta["reply_to_name"] == "韩川、沈知还"
    assert meta["reply_quotes"] == [
        dict(id=first["id"], sender="tester", character="韩川", excerpt=first["content"]),
        dict(id=extra["id"], sender="tester", character="韩川", excerpt=extra["content"]),
        dict(id=second["id"], sender="user2", character="沈知还", excerpt=second["content"]),
    ]
    assert len(room.calls) == 1


@pytest.mark.parametrize("case", ["wrong_text", "wrong_owner", "duplicate", "missing",
                                  "players_only", "other_role", "private_meta", "deleted"])
def test_invalid_or_nonpublic_sources_cannot_be_quoted(room, case):
    options = {"players_only": {"chat_target": "players"}, "other_role": {"target_role": "向导"},
               "private_meta": {"prop_id": "private"}}.get(case, {})
    first = say(room.a, "检查行李架")
    second = say(room.b if case == "wrong_owner" else room.a, "然后检查座位", **options)
    ids = [first["id"], second["id"]]
    text = first["content"] + "\n" + second["content"]
    if case == "wrong_text":
        text += "，这不在原文中"
    elif case == "duplicate":
        ids.append(second["id"])
        text += "\n" + second["content"]
    elif case == "missing":
        ids[-1] = "0" * 32
    answer = ask(room.a, text, ids)
    if case == "deleted":
        mutate_messages(room.directory, lambda rows: [m for m in rows if m["id"] != second["id"]])
    unquoted(save(room.a, answer))


def test_request_identity_and_response_content_must_both_match(room):
    source = say(room.a, "查看时刻表")
    answer = ask(room.a, source["content"], [source["id"]])
    save(room.b, answer, expected=403)
    save(room.b, answer, kind="ai_reply", expected=403)
    unquoted(save(room.a, answer + "臆造的结尾"))
    unquoted(save(room.a, answer, "ai-999-other"))
    with room.a.session_transaction() as session:
        session["session_token"] = "another-login"
    unquoted(save(room.a, answer))


def test_private_prop_question_does_not_become_public_quote(room):
    created = room.a.post("/api/rooms/r-1/props", json={
        "template_id": "letter-1920", "title": "信件",
        "fields": {"salutation": "你好", "body": "私密内容", "signature": "某人"},
    }).json["data"]
    assert room.a.post(f"/api/rooms/r-1/props/{created['id']}/reveal", json={"to": [2]}).status_code == 200
    source = say(room.b, "字迹清晰吗？")
    answer = ask(room.b, source["content"], [source["id"]], prop_id=created["id"])
    assert not any(msg["type"] == "kp" for msg in room.b.get(MESSAGES).json["data"])
    # Neither a manual impersonation nor a deferred publish may expose the private answer.
    save(room.b, answer, expected=403)
    save(room.b, answer, kind="ai_reply", expected=403)
    assert not any(msg["type"] == "kp" for msg in room.a.get(MESSAGES).json["data"])


def test_fake_joint_ids_cannot_quote_another_players_turn(room):
    first = say(room.a, "我去仓库")
    second = say(room.b, "跟上")
    ids = [first["id"], second["id"]]
    answer = ask(room.a, "伪造联合行动", ids, joint_ids=ids)
    assert not room.calls
    unquoted(save(room.a, answer))


def test_socket_reuses_only_the_quote_on_the_published_room_message(room):
    from trpg_server.app_factory import socketio

    app = room.a.application
    app.config["ACTIVE_SOCKET_SESSIONS"] = {}
    app.config[USER_ROOM_MEMBERSHIP_KEY] = {}
    original = say(room.a, "看看桌上那封信")
    saved = save(room.a, ask(room.a, original["content"], [original["id"]]))
    sender = socketio.test_client(app, flask_test_client=room.a)
    receiver = socketio.test_client(app, flask_test_client=room.b)
    try:
        for client in (sender, receiver):
            client.emit("join_room", {"room_id": "r-1"})
            client.get_received()

        def broadcast(mid):
            message = {**saved, "id": mid, "metadata": {**saved["metadata"], "reply_to_name": "另一个人",
                                                        "reply_quotes": [{"excerpt": "无关内容"}]}}
            sender.emit("send_message", {"room_id": "r-1", "message": message})
            incoming = [event for event in receiver.get_received() if event["name"] == "new_message"]
            assert len(incoming) == 1
            return incoming[0]["args"][0]["message"]

        assert broadcast(saved["id"])["metadata"] == saved["metadata"]
        unquoted(broadcast("not-the-persisted-kp-message"))
    finally:
        sender.disconnect()
        receiver.disconnect()
