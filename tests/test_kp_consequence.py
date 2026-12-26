"""Off-script local actions require an attributable, grounded outcome."""
from dataclasses import replace
import json

import pytest

from test_narrative_tools import _context
from test_scene_travel import graph
from trpg_server.agents import kp_consequence as actions, player_roll, scene_travel
from trpg_server.agents.context import AgentRequestContext
from trpg_server.agents.kp_dialogue import Dialogue
from trpg_server.agents.narrative.runtime import NarrativeRuntime
from trpg_server.agents.narrative.state_store import load_narrative_state, save_narrative_state, replay_narrative
from trpg_server.agents.narrative.store import save_bundle
from trpg_server.agents.tools import dice
from trpg_server.agents.tools.narrative import resolve_interaction, reveal_clue, update_npc_state, write_fact


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    dirs = _context(tmp_path)
    ctx = AgentRequestContext(room_id="off-script", room_dir=dirs.room_dir,
                              scenarios_dir=dirs.scenarios_dir, user_id=1)
    save_bundle(ctx.scenarios_dir/"s1", graph())
    members = [dict(user_id=i, username=name, status="active",
                    character_card=dict(id=f"pc{i}", name=name, skills=[
                        dict(name=s, value=60) for s in ["斗殴", "潜行", "侦查"]]))
               for i, name in enumerate(("甲", "乙"), 1)]
    (ctx.room_dir/"info.json").write_text(json.dumps(dict(scenario_id="s1", ruleset_id="coc7", members=members)))
    save_narrative_state(ctx.room_dir, {"location":"station", "party_locations":{"1":"station","2":"inn"}})
    monkeypatch.setattr(player_roll, "_BROADCASTER", None)
    original = dice.roll_room_check
    monkeypatch.setattr(dice, "roll_room_check", lambda a, c, **k: original(a, c, rng=lambda _: c.tool_state.get("rng", 32)))
    return ctx


def start(ctx, line, **extra):
    ctx.tool_state.clear()
    ctx.tool_state.update(scene_actor=str(ctx.user_id), kp_route="stay", **extra)
    rt = NarrativeRuntime.load(ctx)
    dialogue = Dialogue(rt, ctx.user_id, [])
    dialogue.bind_scene(ctx.tool_state)
    return actions.prepare(ctx, rt, dialogue, line)


def roll(ctx, name="斗殴", player="甲"):
    return dice.execute_roll_room_check(dict(player_name=player, name=name, difficulty="regular",
                                             reason="对方正在挣脱，能否控制住他尚不确定"), ctx)


def test_custody_is_neither_prose_nor_another_players_roll(ctx):
    assert "检定" in start(ctx, "我要抓捕格雷，然后再去酒馆")
    assert actions.conflict(ctx, "你一把抓住了格雷。", {})
    assert not actions.conflict(ctx, "你尝试抓住格雷，先做一次力量检定。", {})
    assert roll(ctx, "侦查")["success"]
    assert roll(ctx, "斗殴", "乙")["success"]
    assert not load_narrative_state(ctx.room_dir).get("free_actions")
    result = roll(ctx)
    assert "已被控制" in result["action_outcome"], result
    saved = load_narrative_state(ctx.room_dir)
    assert saved["npc_state"]["gray"]["restrained_by"] == "1"
    assert saved["party_locations"] == {"1": "station", "2": "inn"}
    assert replay_narrative(ctx.room_dir)["free_actions"] == saved["free_actions"]
    assert "仍未被释放" in start(ctx, "观察站台")
    assert actions.conflict(ctx, "格雷推门而入。", saved)
    for changes in ({"location":"inn"}, {"visible":False}, {"follow_party":True}):
        assert "error" in update_npc_state({"npc":"格雷", **changes}, ctx)
    assert "不能重新" in start(ctx, "抓住格雷")
    assert "已解除" in start(ctx, "我放开格雷")
    assert "restrained_by" not in replay_narrative(ctx.room_dir)["npc_state"]["gray"]
    start(ctx, "观察站台")
    assert "error" not in update_npc_state({"npc":"格雷","location":"inn"}, ctx)


def test_pending_action_cannot_write_canon_or_unlock_clues(ctx):
    start(ctx, "我当场逮捕格雷")
    assert "error" in write_fact(dict(subject="格雷", predicate="状态", object="被捕", status="canon"), ctx)
    assert "error" in resolve_interaction(dict(object="key", result="success"), ctx)
    assert "error" in reveal_clue(dict(clue="secret"), ctx)
    assert "error" in update_npc_state(dict(npc="格雷", known_clues=["secret"]), ctx)
    assert not load_narrative_state(ctx.room_dir).get("revealed_clues")


def test_clicked_check_defers_until_the_player_rolls(ctx, monkeypatch):
    start(ctx, "我把格雷按住")
    pending = []
    def broadcast(event, payload):
        if event != "player_dice_request":
            return
        key = (ctx.room_id, payload["request_id"])
        pending.append(bool(load_narrative_state(ctx.room_dir).get("free_actions")))
        pending.append(player_roll.resolve_roll(*key, 2)[1])
        pending.append(player_roll.resolve_roll(*key, 1)[1])
        player_roll.confirm_roll(*key, 1)
        player_roll.complete_roll(*key, 1)

    monkeypatch.setattr(player_roll, "_BROADCASTER", broadcast)
    monkeypatch.setattr(player_roll, "wait_timeout_seconds", lambda _ctx: 1)
    monkeypatch.setattr(dice, "_should_wait_for_player", lambda *a: True)
    result = roll(ctx)
    assert pending == [False, "forbidden", ""]
    assert "已被控制" in result["action_outcome"], result


def test_failure_is_final_for_this_declaration(ctx):
    start(ctx, "抓捕格雷", rng=96)
    failed = roll(ctx)
    assert not failed["success"] and "没能" in failed["action_outcome"]
    ctx.tool_state["rng"] = 10
    assert "action_outcome" not in roll(ctx)
    assert "没能" in actions.conflict(ctx, "格雷被你抓获。", {})
    assert replay_narrative(ctx.room_dir)["free_actions"]["last"]["1"]["success"] is False


def test_ambush_prepares_only_a_position_and_ends_on_departure(ctx):
    assert "潜行" in start(ctx, "我在这里设伏")
    assert "尚未发动" in roll(ctx,"潜行")["action_outcome"]
    assert actions.conflict(ctx, "你已经抓住了目标。", {})
    assert "已就地设伏" in start(ctx, "等待")
    ctx.tool_state.clear()
    scene_travel.prepare_trip(ctx, "去酒馆")
    assert not replay_narrative(ctx.room_dir)["free_actions"]["ambushes"]
    assert not load_narrative_state(ctx.room_dir)["free_actions"]["ambushes"]


def test_stand_down_is_an_explicit_owner_action(ctx):
    start(ctx, "我在这里埋伏")
    roll(ctx, "潜行")
    assert "目前没有" in start(replace(ctx, user_id=2, tool_state={}), "撤销埋伏")
    assert "已就地设伏" in start(ctx, "继续观察")
    assert "撤销了" in start(ctx, "我取消埋伏")
    assert not replay_narrative(ctx.room_dir)["free_actions"]["ambushes"]


@pytest.mark.parametrize("line", ["昨天我逮捕格雷了吗？", "我不会抓住格雷", "如果格雷出现我就抓他", "我抓住绳子",
                                  "我让乙逮捕格雷", "我准备去火车站抓住格雷", "我说：抓住格雷！", "我观察格雷"])
def test_ordinary_or_hypothetical_actions_do_not_grant_control(ctx, line):
    start(ctx, line)
    assert "local_action" not in ctx.tool_state


def test_hidden_or_absent_npc_never_disclosed_or_moved(ctx):
    bundle = graph()
    bundle.nodes[:] = [replace(n, visibility="hidden") if n.id == "gray" else n for n in bundle.nodes]
    save_bundle(ctx.scenarios_dir/"s1", bundle)
    for name in ("格雷", "凯文", "甲", "未出现的人"):
        hint = start(ctx, f"我抓住{name}")
        assert "同一处" in hint and name not in hint
        assert "action_outcome" not in roll(ctx)
        assert "error" in update_npc_state({"npc":name, "location":"station"},ctx)
    assert not load_narrative_state(ctx.room_dir).get("free_actions")


def test_cancel_does_not_write_an_outcome(ctx, monkeypatch):
    start(ctx, "我抓捕格雷")
    def cancel(event, payload):
        if event == "player_dice_request":
            player_roll.cancel_roll(ctx.room_id, payload["request_id"])

    monkeypatch.setattr(player_roll, "_BROADCASTER", cancel)
    monkeypatch.setattr(player_roll, "wait_timeout_seconds", lambda _ctx: 1)
    monkeypatch.setattr(dice, "_should_wait_for_player", lambda *a: True)
    assert roll(ctx)["cancelled"]
    assert not load_narrative_state(ctx.room_dir).get("free_actions")


@pytest.mark.parametrize("change", ["card", "unconscious", "location", "scene", "target"])
def test_revalidate_actor_and_scene_after_wait(ctx, change):
    start(ctx, "抓住格雷")
    path = ctx.room_dir/"info.json"
    info = ctx.room_info()
    if change == "location":
        state = load_narrative_state(ctx.room_dir)
        state["party_locations"]["1"] = "inn"
        save_narrative_state(ctx.room_dir, state)
    elif change == "target":
        other = replace(ctx, tool_state={}, user_id=2)
        assert "error" not in update_npc_state({"npc":"格雷","location":"pub"}, other)
    elif change == "card":
        info["members"][0]["character_card"]["id"] = "new"
    elif change == "scene":
        info["dialogue_epoch"] = "other"
    else:
        info["members"][0]["character_state"] = {"unconscious": True}
    path.write_text(json.dumps(info))
    result = roll(ctx)
    assert "已被控制" not in result["action_outcome"]
    assert not load_narrative_state(ctx.room_dir).get("free_actions")


def test_do_not_capture_at_other_places_or_through_a_wall(ctx):
    for line, tools in (("我在安心客栈大堂抓住格雷", {}), ("我抓住格雷", {"scene_detail": "厨房"})):
        start(ctx, line, **tools)
        assert ctx.tool_state["local_action"].blocked
        assert "action_outcome" not in roll(ctx)


def test_release_requires_the_right_actor_and_unambiguous_intent(ctx):
    start(ctx, "我抓住格雷")
    roll(ctx)
    state = load_narrative_state(ctx.room_dir)
    state["party_locations"]["2"] = "station"
    save_narrative_state(ctx.room_dir, state)
    second = replace(ctx, user_id=2, tool_state={})
    assert "没有" in start(second, "我放开格雷")
    for proposal in ["我考虑放开格雷", "我不放开格雷", "要是放开格雷呢？", "我想释放格雷的同伙"]:
        start(ctx, proposal)
        assert load_narrative_state(ctx.room_dir)["npc_state"]["gray"]["restrained_by"] == "1"


def test_http_uses_the_same_check_result_and_does_not_replay(tmp_path, monkeypatch):
    import test_hint_guard as web
    from trpg_server.agents import turn_pipeline

    web._write_room(tmp_path, suggestions_enabled=False)
    directory = tmp_path/"rooms/r-1"
    info = json.loads((directory/"info.json").read_text())
    info.update(room_mode="scripted", scenario_id="s1", scenario_binding="required", active_scene_id="station")
    info["members"][0]["character_card"] = {"name":"甲", "skills":[{"name":"斗殴", "value":60}]}
    (directory/"info.json").write_text(json.dumps(info))
    scenario = tmp_path/"scenarios/s1"
    scenario.mkdir(parents=True)
    (scenario/"scenario.json").write_text('{"id":"s1","modules":[]}')
    save_bundle(scenario, graph())
    save_narrative_state(directory, {"location":"station","clock":{"turn":3}})
    client = web._app(tmp_path).test_client()
    web._login(client)
    monkeypatch.setattr(turn_pipeline, "prepare_voice", lambda *a, **kw: {})
    web._stub_pipeline(monkeypatch, "格雷推门而入。")
    monkeypatch.setattr(player_roll, "_BROADCASTER", None)
    original = dice.roll_room_check
    monkeypatch.setattr(dice, "roll_room_check", lambda a, c, **k: original(a, c, rng=lambda _: 32))
    outcomes = []
    def complete(**kwargs):
        ctx = kwargs["context"]
        result = roll(ctx)
        outcomes.append(result.get("action_outcome"))
        return turn_pipeline.AgentCompletionResult(content="你抓住了格雷。", direct_messages=[], tool_messages=[])

    def send(line):
        response = client.post("/api/chat", json={"room_id":"r-1","content":line}, headers={"X-CSRF-Token":"csrf"})
        assert response.status_code == 200, response.json
        return response.json["content"]

    monkeypatch.setattr(turn_pipeline, "run_agent_completion", complete)
    assert "抓住" in send("我要抓捕格雷，然后去酒馆")
    assert "已被控制" in outcomes[0]
    assert load_narrative_state(directory)["location"] == "station"
    web._stub_pipeline(monkeypatch, "格雷推门而入。")
    assert "推门而入" not in send("我继续观察周围")
    assert load_narrative_state(directory)["npc_state"]["gray"]["restrained_by"] == "1"
