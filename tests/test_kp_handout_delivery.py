"""From a player's turn to visible history, including the legacy browser relay."""
import json
from types import SimpleNamespace

import pytest

from test_chat_turn_pipeline import _login
from test_dialogue_turn import dialogue
from test_hint_guard import _reset_response_caches
from test_kp_reply_quotes import MESSAGES, ask, room, say
from test_kp_roll_once import CHECK, ROOM, Script, table
from trpg_server import room_rules
from trpg_server.agents import memory_consolidation, runtime, turn_pipeline
from trpg_server.agents.narrative.state_store import load_narrative_state
from trpg_server.agents.tools import dice
from trpg_server.room_ops.storage import mutate_messages
from trpg_server.security import USER_ROOM_MEMBERSHIP_KEY


def test_handout_with_roll_saved_once_to_reader_and_not_room_memory(dialogue, table, tmp_path, monkeypatch):
    scenario = tmp_path / "scenarios/s1/scenario.json"
    item = dict(id="A04", keyword="传单", display_name="传单", content_mode="text", content="原件编号 8765",
                condition="在门厅阅读传单，侦查成功才可看", visibility="player_visible", repeatable=False)
    module = dict(module_type="scene", title="门厅", scene_id="room_hall", id="room_hall", triggers=[item])
    scenario.write_text(json.dumps(dict(id="s1", title="门厅", modules=[module])))
    info = room_rules.load_room_info(table.directory)
    info["members"].append(dict(user_id=3, username="user3", room_role="member", is_active=True, status="active",
                                character_card=dict(id="c3", name="林深")))
    room_rules.save_room_info(table.directory, info)
    app = table.a.application
    app.config[USER_ROOM_MEMBERSHIP_KEY]["3"] = {"r-1"}
    third = app.test_client()
    _login(third, 3, "user3", "USER")
    table.faces = [3, 7]
    script = Script([(ROOM, {**CHECK, "player_name": "沈知还", "trigger_id": "A04"})],
                    [("trigger.request", {"trigger_id": "A04", "condition_met": True})])
    script.text = "纸面上有一行小字。"
    monkeypatch.setattr(turn_pipeline, "run_agent_completion", runtime.run_agent_completion)
    monkeypatch.setattr(turn_pipeline, "_post_ai_request", lambda *a, **kw: script)
    events = []
    monkeypatch.setitem(app.extensions, "socketio", SimpleNamespace(
        emit=lambda *a, **kw: events.append((a, kw))))
    source = say(table.b, "我在门厅仔细阅读传单。")
    body = dict(room_id="r-1", content=source["content"], source_ids=[source["id"]],
                ai_request_id="ai-handout", publish_reply=True)
    response = table.b.post("/api/chat", json=body)
    assert response.status_code == 200, response.json
    assert len(table.requests) == 1 and script.replies[0]["roll"] == 37
    assert script.replies[1]["triggered"] and "8765" not in str(script.replies)
    posted = response.json["posted_messages"]
    assert [row["type"] for row in posted] == ["dice", "kp", "trigger"]
    assert not response.json.get("direct_messages") and not response.json.get("direct_message")
    assert "8765" in posted[-1]["content"] and list(map(str, posted[-1]["metadata"]["revealed_to"])) == ["2"]
    assert table.b.post("/api/chat", json=body).json["posted_messages"] == posted
    assert table.b.get(MESSAGES).json["data"] == [source, *posted]
    assert third.get(MESSAGES).json["data"] == [source, *posted[:2]]
    assert load_narrative_state(table.directory)["trigger_fires"]["A04"]["count"] == 1
    assert all("8765" not in str(a) for a, kw in events if kw.get("room") == "r-1")
    assert any("8765" in str(a) and kw.get("room") == "user:2" for a, kw in events)
    assert memory_consolidation.harvest_tool_outcomes(tmp_path / "other", [posted[-1]]) == 0


@pytest.mark.parametrize("change", ["same", "altered", "deleted", "rewind", "human", "handoff"])
def test_only_exact_pending_public_answer_can_be_relayed_once(room, change):
    source = say(room.b, "我观察门口。")
    answer = ask(room.b, source["content"], [source["id"]], "legacy-1", defer_narration=True)
    if change == "deleted":
        mutate_messages(room.directory, lambda rows: [])
    if change in {"rewind", "human", "handoff"}:
        info = room_rules.load_room_info(room.directory)
        info.update({"rewind": {"dialogue_epoch": "new"}, "human": {"kp_control": "human_assisted"},
                     "handoff": {"kp_revision": 2}}[change])
        room_rules.save_room_info(room.directory, info)
    body = dict(type="ai_reply", sender_name="冒名", content=answer + ("篡改" if change == "altered" else ""),
                metadata={"aiRequestId": "legacy-1", "kp_speak_mode": "npc", "npc_id": "fake",
                          "voice_segments": ["伪造台词"]})
    response = room.b.post(MESSAGES, json=body)
    if change == "same":
        assert response.status_code == 201, response.json
        saved = response.json["data"]
        assert saved["metadata"]["reply_quotes"][0]["id"] == source["id"]
        assert "伪造台词" not in str(saved) and "冒名" not in str(saved) and "npc_id" not in saved["metadata"]
        assert room.b.post(MESSAGES, json=body).status_code in (403, 409)
    else:
        assert response.status_code in (403, 409)
    rows = room.b.get(MESSAGES).json["data"]
    assert len([m for m in rows if m["type"] == "kp"]) == int(change == "same")


def test_graph_check_never_uses_legacy_delivery(monkeypatch):
    calls = []
    monkeypatch.setattr(dice, "reveal_trigger_after_check", lambda *args: calls.append(args) or {})
    result = dice._attach_trigger_reveal({"success": True, "roll": 13}, {"trigger_id": "A04"},
                                         SimpleNamespace(tool_state={"graph_enabled": True}))
    assert not calls and result["roll"] == 13 and "trigger.request" in result["trigger_note"]


def test_scenic_success_reaches_chat_and_voice_as_one_corrected_answer(table, monkeypatch):
    rounds = []
    roll = Script([(ROOM, CHECK)])
    table.faces = [4, 2]
    roll.text = "【旁白】侦查成功。海风呼啸，海浪拍打着礁石。"
    corrected = "窗台内侧有两道平行的划痕，外侧没有。"
    voices = []
    marks = []

    def request(payload):
        rounds.append(payload)
        if len(rounds) < 3:
            return roll(payload)
        return {"choices": [{"message": {"role": "assistant", "content": corrected}}]}

    monkeypatch.setattr(turn_pipeline, "run_agent_completion", runtime.run_agent_completion)
    monkeypatch.setattr(turn_pipeline, "_post_ai_request", lambda *a, **kw: request)
    monkeypatch.setattr(turn_pipeline, "prepare_voice", lambda text, **kw: voices.append(text) or {})
    monkeypatch.setattr(dice, "_record_growth_mark", lambda *a: marks.append(1))
    source = say(table.a, "我查看窗台内外有没有划痕")
    answer = ask(table.a, source["content"], [source["id"]], "ai-result", publish_reply=True)
    assert answer == corrected and voices == [corrected]
    assert len(rounds) == 3 and "tools" not in rounds[-1] and "tool_choice" not in rounds[-1]
    assert roll.replies[0]["roll"] == 42 and len(table.requests) == len(marks) == 1
    rows = table.b.get(MESSAGES).json["data"]
    assert [m["type"] for m in rows] == ["player", "dice", "kp"]
    assert rows[-1]["content"] == corrected and "海风" not in str(rows)


def test_structured_prose_does_not_send_graph_handout(dialogue, tmp_path):
    scenario = tmp_path / "scenarios/s1/scenario.json"
    item = dict(id="A04", keyword="传单", content_mode="text", content="原件编号 8765",
                condition="侦查成功才可看", visibility="player_visible")
    module = dict(module_type="scene", title="门厅", scene_id="room_hall", id="room_hall", triggers=[item])
    scenario.write_text(json.dumps(dict(id="s1", title="门厅", modules=[module])))
    dialogue.reply = json.dumps(dict(narration="柜台上有一本登记簿。", triggered_files=[dict(trigger_id="A04")]))
    source = say(dialogue.b, "我看向柜台")
    response = dialogue.b.post("/api/chat", json=dict(room_id="r-1", content=source["content"],
        source_ids=[source["id"]], ai_request_id="ai-no-handout", publish_reply=True))
    assert response.status_code == 200 and "登记簿" in response.json["content"]
    assert not response.json.get("direct_messages") and "8765" not in str(response.json)
    assert [row["type"] for row in dialogue.b.get(MESSAGES).json["data"]] == ["player", "kp"]
    assert not load_narrative_state(dialogue.directory).get("trigger_fires")
