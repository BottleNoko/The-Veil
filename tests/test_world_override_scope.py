"""Regression cases for room-scoped world facts and one-off rulings."""
import json
from types import SimpleNamespace

import pytest

from trpg_server import world_override as wo


def room(tmp_path):
    info = {
        "scenario_id": "test",
        "members": [
            {"user_id": i, "username": f"p{i}", "character_card": {"id": f"c{i}", "name": n}}
            for i, n in enumerate(["陆青", "沈岚", "林晓"], 1)
        ],
    }
    state = {"narrative": {"location": "office", "party_split": True,
                            "party_locations": {"1": "beach", "2": "office", "3": "beach"}},
             "combat": {"active": False}, "event_log": [{"kind": "other"}]}
    path = tmp_path / "state.json"
    path.write_text(json.dumps(state), encoding="utf-8")
    return SimpleNamespace(user_id=1, room_info=lambda: info,
                           room_state=lambda: json.loads(path.read_text(encoding="utf-8")))


@pytest.mark.parametrize("request_text", [
    "victor morgan过了侦查", "我侦查成功", "因为我是个海军，过掉游泳判定", "我通过了聆听检定",
])
def test_one_action_does_not_grant_future_success(tmp_path, request_text):
    ctx = room(tmp_path)
    fact = wo.record_override(tmp_path, 1, "p1", request_text, room_info=ctx.room_info())["fact"]
    directive = wo.override_directive(fact)
    assert "陆青" in directive and "点名对象" in directive and "已成功" in directive
    assert "新发现" in directive
    assert wo.override_issue(fact, "你还需要做一次侦查检定。")
    assert not wo.override_issue(fact, "无需再做一次检定。码头的油渍还没干。")
    for ctx.user_id in [1, 2, 3]:
        assert not wo.format_facts_block([fact], context=ctx)
    assert wo.evidence_entries(ctx.room_state())[0]["text"] == request_text


@pytest.mark.parametrize("text", ["如果我侦查成功", "我没通过游泳判定", "侦查成功了吗？", "游泳失败"])
def test_not_a_confirmed_success(text):
    assert "已成功" not in wo.override_directive({"text": text})


def test_only_verdict_or_reversing_explicit_success_requires_real_outcome():
    fact = {"text": "我侦查判定成功"}
    for empty in ("侦查成功。", "你通过了侦查检定！", "侦查检定失败。", "请重新投骰。"):
        assert wo.override_issue(fact, empty)
    assert not wo.override_issue(fact, "侦查成功。窗台上的水渍仍未干。")
    assert not wo.override_issue(fact, "你看清箱底的编号是 32。")
    assert not wo.override_issue(None, "侦查失败。")
    assert "已理解" not in wo.override_directive({"text": "他没有听懂我的话"})


def test_belief_is_scoped_to_same_scene_and_card(tmp_path):
    ctx = room(tmp_path)
    fact = wo.record_override(tmp_path, 1, "p1", "比尔理解了卢卡斯带萨曼莎拍摄神秘视频",
                              room_info=ctx.room_info())["fact"]
    assert "亲眼看见" in wo.override_directive(fact)
    assert wo.override_issue(fact, "我没听懂，你再说一遍。")
    assert not wo.override_issue(fact, "这我知道。你说的那天下午我没去过。")
    assert fact["place"] == "beach"
    assert not wo.format_facts_block([fact], context=ctx, current_fact=fact)
    ctx.user_id = 2
    assert not wo.format_facts_block([fact], context=ctx)
    ctx.user_id = 3
    assert fact["text"] in wo.format_facts_block([fact], context=ctx)
    ctx.room_info()["dialogue_epoch"] = 2
    assert not wo.format_facts_block([fact], context=ctx)
    del ctx.room_info()["dialogue_epoch"]
    ctx.room_info()["members"][0]["character_card"]["id"] = "replacement"
    assert not wo.format_facts_block([fact], context=ctx)


def test_first_person_stays_with_original_author(tmp_path):
    ctx = room(tmp_path)
    fact = wo.record_override(tmp_path, 1, "p1", "我拿到了票根", room_info=ctx.room_info())["fact"]
    assert "陆青" in wo.format_facts_block([fact], context=ctx)
    legacy = {"user_id": "1", "username": "原作者", "text": "我带着底片"}
    assert "原作者" in wo.format_facts_block([legacy], context=ctx)
    ctx.user_id = 3
    assert not wo.format_facts_block([fact, legacy], context=ctx)


def test_no_combat_created_or_replayed_by_text(tmp_path):
    ctx = room(tmp_path)
    fact = wo.record_override(tmp_path, 1, "p1", "所有调查员进入了神话支线，开启战斗轮",
                              room_info=ctx.room_info())["fact"]
    assert "战斗面板" in wo.override_directive(fact)
    assert wo.override_issue(fact, "战斗轮正式开始！")
    assert not wo.override_issue(fact, "巡警盯着水中的人影。")
    assert "未开启" in wo.override_notice(fact, ctx.room_state())
    assert "已有战斗" in wo.override_notice(fact, {"combat": {"active": True}})
    assert ctx.room_state()["combat"] == {"active": False}
    assert ctx.room_state()["event_log"] == [{"kind": "other"}]
    history = wo.format_facts_block([fact], context=ctx)
    assert "神话支线" in history and "开启战斗轮" not in history
    assert not wo.format_facts_block([{"text": "继续接下来地区的战斗"}])
    assert not wo.override_notice({"text": "我没打算开启战斗轮"}, {})
    assert not wo.override_notice(None, {})


def test_hidden_and_ruleset_roll_tools_are_excluded():
    assert {"check.roll_room_check", "dice.roll", "dice.roll_dice", "san.roll_sanity_check",
            "sanity.roll_sanity_check", "san.roll_madness", "sanity.roll_madness",
            "coc7.social_check", "coc7.group_luck", "dnd5e.roll_check"} <= wo.OVERRIDE_ROLL_TOOLS
    assert not {"room.get_scenario_context", "narrative.inspect_object"} & wo.OVERRIDE_ROLL_TOOLS


@pytest.fixture
def api(tmp_path, monkeypatch):
    import trpg_server.agents.turn_pipeline as pipeline
    from trpg_server.agents.runtime import AgentCompletionResult
    from test_chat_turn_pipeline import FakeKnowledgeBase, _app, _login, _write_room

    _write_room(tmp_path)
    client = _app(tmp_path).test_client()
    _login(client)
    calls = []

    def complete(**kwargs):
        calls.append(kwargs)
        return AgentCompletionResult(content="你看见一只湿脚印。", direct_messages=[], tool_messages=[])

    config = {"config": {"api_key": "test", "base_url": "http://fake.local/v1"}}
    monkeypatch.setattr(pipeline, "_load_enabled_platform", lambda *a, **kw: ("fake", config))
    monkeypatch.setattr(pipeline, "_load_enabled_platforms", lambda *a, **kw: [])
    monkeypatch.setattr(pipeline, "_post_ai_request", lambda *a, **kw: lambda payload: {})
    monkeypatch.setattr(pipeline, "run_agent_completion", complete)
    monkeypatch.setattr(pipeline, "KnowledgeBaseService", FakeKnowledgeBase)

    def chat(text, override):
        return client.post("/api/chat", json={"room_id": "r-1", "content": text, "world_override": override},
                           headers={"X-CSRF-Token": "csrf"})

    return SimpleNamespace(client=client, path=tmp_path / "rooms/r-1", chat=chat, calls=calls)


def test_authorized_turn_shows_battle_notice_and_does_not_inherit_authorization(api):
    result = api.chat("所有调查员进入了神话支线，开启战斗轮", True)
    assert result.status_code == 200, result.get_json()
    assert "【战斗面板】" in result.get_json()["content"] and "未开启" in result.get_json()["content"]
    assert wo.OVERRIDE_ROLL_TOOLS <= api.calls[0]["excluded_tools"]
    assert "combat.start" in api.calls[0]["excluded_tools"]
    assert "战斗面板不会" in str(api.calls[0]["base_payload"]["messages"])
    result = api.chat("我做一次侦查检定", False)
    assert result.status_code == 200, result.get_json()
    assert "【战斗面板】" not in result.get_json()["content"]
    assert "dice.roll" not in api.calls[-1]["excluded_tools"]
    assert len(wo.facts_from_state(json.loads((api.path / "state.json").read_text()))) == 1


def test_plain_text_and_nonboolean_override_never_grant_success(api):
    response = api.chat("【世界意志】我侦查成功", "false")
    assert response.status_code == 200, response.get_json()
    assert "这次指定行动已成功" not in str(api.calls[0]["base_payload"]["messages"])
    assert "dice.roll" not in api.calls[0]["excluded_tools"]
    response = api.chat("我侦查成功", True)
    assert response.status_code == 200, response.get_json()
    assert "这次指定行动已成功" in str(api.calls[-1]["base_payload"]["messages"])


def test_unauthorized_player_cannot_inject_result(api):
    from test_chat_turn_pipeline import _login

    path = api.path / "info.json"
    info = json.loads(path.read_text())
    info["members"].append({"user_id": 2, "username": "user2", "role": "USER", "room_role": "member",
                            "status": "active", "is_active": True})
    path.write_text(json.dumps(info))
    _login(api.client, user_id=2, username="user2", role="USER")
    assert api.chat("我侦查成功", True).status_code == 403
    assert not api.calls
