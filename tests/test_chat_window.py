import json

from test_chat_turn_pipeline import _app, _login, _write_room
from trpg_server.agents.prompt_builder import build_prompt_layers
from trpg_server.room_ops.storage import _write_messages


def test_window_filters_before_paging_without_changing_history(tmp_path):
    _write_room(tmp_path)
    room = tmp_path / "rooms/r-1"
    file = room / "info.json"
    info = json.loads(file.read_text())
    info["members"].append(dict(user_id=2, username="user2", role="USER",
                                status="active", is_active=True, room_role="player"))
    file.write_text(json.dumps(info))
    messages = [dict(id=f"m{i}", type="kp", content=str(i)) for i in range(120)]
    messages.append(dict(id="secret", type="prop", metadata={"revealed_to": [1]}))
    _write_messages(room, messages)
    client = _app(tmp_path).test_client()
    _login(client, 2, "user2", "USER")
    base = "/api/rooms/r-1"
    def get(path):
        return client.get(base + path).get_json()["data"]
    assert "messages" not in get("?message_limit=0")
    page = get("?message_limit=50")
    url = "/messages?message_limit=50&before_message="
    for start in (70, 20, 0):
        assert page["messages"] == messages[start:20 if not start else start+50]
        assert page["messages_before"] == (f"m{start}" if start else None)
        if start:
            page = get(url + page["messages_before"])
    assert client.get(base + url + "secret").status_code == 409
    assert get("/messages") == messages[:-1]
    _login(client)
    assert get("")["messages"] == messages


def test_keep_retrieval_ids_and_distinct_endings():
    a, b = "场景" * 650, "线索" * 650
    cards = [dict(chunk_id=f"chunk-{i}", text=text) for i,text in enumerate([a,b,b,b+"尾声"])]
    result = build_prompt_layers("rules", {}, {"content": a}, {}, [], "调查",
                                 retrieval_results=cards, retrieval_full=True)
    content = str(result.messages)
    assert content.count(a) == 1 and content.count(b) == 2 and b+"尾声" in content
    assert all(card["chunk_id"] in content for card in cards)
