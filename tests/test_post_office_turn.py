"""Exercise real player submissions, with the model and speech service stubbed."""
import json
from dataclasses import replace

import pytest

from test_kp_reply_quotes import room, ask, say, save
from test_post_office_travel import _town
from trpg_server import room_rules
from trpg_server.agents import turn_pipeline
from trpg_server.agents.narrative.state_store import (
    load_narrative_state, replay_narrative, save_narrative_state,
)
from trpg_server.agents.narrative.store import save_bundle


@pytest.fixture
def town(room, tmp_path, monkeypatch):
    info = room_rules.load_room_info(room.directory)
    info.update(room_mode="scripted", scenario_id="s1", scenario_binding="required", active_scene_id="104")
    room_rules.save_room_info(room.directory, info)
    room.scenario = tmp_path / "scenarios/s1"
    room.scenario.mkdir(parents=True)
    (room.scenario / "scenario.json").write_text('{"id":"s1","modules":[]}', encoding="utf-8")
    save_bundle(room.scenario, _town())
    save_narrative_state(room.directory, {"location": "104", "clock": {"turn": 3}})
    room.speech = []
    room.answer = "邮局门前有一盏灯。"

    def complete(**kwargs):
        room.calls.append("\n".join(x["content"] for x in kwargs["base_payload"]["messages"]))
        return turn_pipeline.AgentCompletionResult(content=room.answer)

    monkeypatch.setattr(turn_pipeline, "run_agent_completion", complete)
    monkeypatch.setattr(turn_pipeline, "prepare_voice", lambda text, **kw: room.speech.append(text) or {})
    return room


def test_single_player_cannot_speak_for_party(town):
    town.answer = "酒店门一开，冷气涌进来。三个人踩着被雪压实的路面往街心走。"
    player = say(town.a, "三个人一起出发去邮局打听消息")
    result = ask(town.a, player["content"], [player["id"]])
    assert "邮局" in result and "三个人" not in result and "韩川" in result
    assert town.speech == [result]
    assert "酒店大堂" in town.calls[-1] and "雪中的主街" in town.calls[-1]
    assert "1人" in town.calls[-1]
    assert load_narrative_state(town.directory)["party_locations"] == {"1": "105", "2": "104"}
    again = ask(town.a, player["content"], [player["id"]])
    assert again == result and len(town.calls) == 1
    assert load_narrative_state(town.directory)["visit_log"] == ["105"]


@pytest.mark.parametrize("second_text", ["我跟韩川一起", "我也去邮局", "我从酒店走到邮局去", "我跟韩川一起去邮局"])
def test_confirmed_party_receives_one_arrival_and_quotes(town, second_text):
    first = say(town.a, "去邮局打听消息", collect=True)
    second = say(town.b, second_text, collect=True)
    path = f"/api/rooms/r-1/joint-turns/{second['joint_window']['id']}/{second['id']}"
    actions = town.b.post(path, json={"advance": True}).json["data"]["actions"]
    ids = [a["id"] for a in actions]
    assert ids == [first["id"], second["id"]]
    town.answer = "你们两个人走进邮局。门口有一盏灯。"
    result = ask(town.b, "伪造的目的地", [], joint_ids=ids, defer_narration=True)
    assert "一盏灯" in result and len(town.calls) == 1
    assert result.count("韩川、沈知还已抵达邮局") == 1
    assert "2人" in town.calls[0]
    assert save(town.b, result, kind="ai_reply")["metadata"]["reply_to_name"] == "韩川、沈知还"
    state = load_narrative_state(town.directory)
    assert state["visit_log"] == ["105"]
    assert state["party_locations"] == {"1": "105", "2": "105"}
    assert replay_narrative(town.directory)["party_locations"] == state["party_locations"]
    moves = [json.loads(line) for line in (town.directory / "story_ledger.jsonl").read_text().splitlines()]
    assert [e["payload"]["via"] for e in moves if e["kind"] == "move"] == [["103", "102"]]


def test_route_needing_a_stop_explains_before_model_call(town):
    graph = _town()
    graph.nodes[2] = replace(graph.nodes[2], on_enter=[{"action": "private_event"}])
    save_bundle(town.scenario, graph)
    result = ask(town.a, "去邮局", [])
    assert "酒店大堂" in result and "private_event" not in result
    assert not town.calls
    assert load_narrative_state(town.directory)["location"] == "104"
