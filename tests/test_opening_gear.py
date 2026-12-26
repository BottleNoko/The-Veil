import json

import pytest

from test_chat_turn_pipeline import _app, _login, _write_room
from test_hint_guard import _stub_pipeline
from trpg_server import room_rules
from trpg_server.agents import turn_pipeline
from trpg_server.agents.tools import room


@pytest.fixture
def game(tmp_path, monkeypatch):
    _write_room(tmp_path)
    folder = tmp_path / "rooms" / "r-1"
    info = room_rules.load_room_info(folder)
    info["members"][0]["character_card"] = dict(id="a", name="林", equipment=[dict(name="笔记本", quantity=1)])
    for uid, extra in [(2, {}), (3, {"is_spectator": True}), (4, {"is_active": False}), (5, {})]:
        card = dict(id=f"c{uid}", name="林", weapons=[dict(name="短剑", damage="1d4")])
        if uid == 5:
            card["preset_card_id"] = "p1"
        info["members"].append(dict(user_id=uid, username=f"user{uid}", character_card=card, **extra))
    info.update(room_mode="scripted", scenario_binding="required", scenario_id=12, ruleset_id="coc7")
    room_rules.save_room_info(folder, info)
    app = _app(tmp_path)
    _stub_pipeline(monkeypatch, "大雨落下。")
    monkeypatch.setattr(turn_pipeline, "narrative_available", lambda *a: False)
    monkeypatch.setattr(turn_pipeline, "prepare_voice", lambda *a, **k: {})
    monkeypatch.setattr(room, "_find_scenario", lambda *a: {"id": 12, "era": "1920年代", "modules": [
        dict(module_type="opening", content="进入大厅前交出所有武器。"),
        dict(module_type="opening", send_to_ai=False, content="隐蔽文字"),
        dict(module_type="clue", content="真相")]})
    calls = []
    decisions = {"checked": 2, "issues": [[2, "scenario"]]}

    def answer(payload):
        assert "tools" not in payload
        calls.append(json.loads(payload["messages"][-1]["content"]))
        if decisions.get("timeout"):
            raise TimeoutError()
        return {"choices": [{"message": {"content": json.dumps(decisions)}}],
                "usage": {"prompt_tokens": 200, "completion_tokens": 24}}

    monkeypatch.setattr(turn_pipeline, "_post_ai_request", lambda *a, **k: answer)
    client = app.test_client()

    def start(token=None, uid=1):
        _login(client, uid, "tester" if uid == 1 else "user2", "ADMIN" if uid == 1 else "USER")
        return client.post("/api/chat", json={"room_id": "r-1", "scenario_start": True,
                                             "content": "@KP 开启剧本", "equipment_approval": token},
                           headers={"X-CSRF-Token": "csrf"})
    return folder, start, calls, decisions


def test_review_before_opening_and_explicit_approval(game):
    folder, start, calls, _ = game
    original = room_rules.load_room_info(folder)
    assert start(uid=2).status_code == 403
    assert not calls
    response = start()
    assert response.status_code == 409, response.json
    flag = response.json["equipment_review"]
    assert flag["warnings"] == ["林（user2） · 短剑 × 1 — 与剧本明确的携带限制冲突"]
    assert room_rules.load_room_info(folder) == original
    assert len(calls) == 1 and calls[0]["条数"] == 2
    assert calls[0]["装备"][1]["damage"] == "1d4"
    text = json.dumps(calls[0], ensure_ascii=False)
    assert "1920年代" in text and "交出所有武器" in text
    assert "真相" not in text and "隐蔽文字" not in text and "user2" not in text
    assert start(flag["approval"], uid=2).status_code == 403
    result = start(flag["approval"])
    assert result.status_code == 200, result.json
    assert len(calls) == 1 and "equipment_review" not in result.json
    saved = room_rules.load_room_info(folder)
    assert saved["scenario_started_at"] and saved["members"] == original["members"]
    assert start().status_code == 409
    assert len(calls) == 1


def test_forged_or_stale_approval_and_invalid_quantity(game):
    folder, start, calls, _ = game
    warning = start("fake").json["equipment_review"]
    info = room_rules.load_room_info(folder)
    info["members"][0]["character_card"]["equipment"][0]["quantity"] = -1
    room_rules.save_room_info(folder, info)
    result = start(warning["approval"])
    assert len(calls) == 2 and result.status_code == 409
    assert "数量" in result.json["equipment_review"]["warnings"][0]
    assert not room_rules.load_room_info(folder).get("scenario_started_at")


@pytest.mark.parametrize("bad", [{"timeout": True}, {"checked": 1}, {"issues": [[999, "era"]]},
                                 {"issues": [[1, "不应返回的模型原文"]]}])
def test_failed_or_invalid_review_is_not_a_pass(game, bad):
    folder, start, calls, decisions = game
    decisions.update(bad)
    result = start()
    assert result.status_code == 409
    assert "未能完成" in result.json["equipment_review"]["warnings"][0]
    assert "模型原文" not in str(result.json)
    assert not room_rules.load_room_info(folder).get("scenario_started_at")


@pytest.mark.parametrize("empty", [False, True])
def test_clear_gear_and_presets_need_no_confirmation(game, empty):
    folder, start, calls, decisions = game
    decisions["issues"] = []
    if empty:
        info = room_rules.load_room_info(folder)
        for member in info["members"][:2]:
            member["character_card"].update(equipment=[], weapons=[])
        room_rules.save_room_info(folder, info)
    result = start()
    assert result.status_code == 200, result.json
    assert len(calls) == (0 if empty else 1)
    assert room_rules.load_room_info(folder).get("scenario_started_at")
