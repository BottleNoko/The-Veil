"""Private, game-time-only NPC plans in disposable narrative rooms."""
import pytest

from trpg_server import room_clock
from trpg_server.agents import kp_world
from trpg_server.agents.case_record import CaseRecord, time_change
from trpg_server.agents.context import AgentRequestContext
from trpg_server.agents.narrative import ledger, state_store
from trpg_server.agents.narrative.model import NarrativeNode, NarrativeEdge, NarrativeBundle
from trpg_server.agents.narrative.runtime import NarrativeRuntime
from trpg_server.agents.narrative.store import build_index
from trpg_server.room_rules import load_room_info, save_room_info
from trpg_server.room_time_commands import handle_room_time_command


@pytest.fixture
def world(tmp_path):
    bundle = NarrativeBundle(scenario_id="case", nodes=[
        NarrativeNode("inn", "location", "旅馆", objects=[{"id": "register", "name": "登记簿"}]),
        NarrativeNode("post", "location", "邮局"), NarrativeNode("field", "location", "农田"),
        NarrativeNode("jack", "npc", "张三", parent="inn",
                      body="十分钟后去邮局。次日通知李四。五分钟后看守登记簿。半小时后去农田。"),
        NarrativeNode("lee", "npc", "李四", parent="inn"),
    ], edges=[NarrativeEdge("road", "inn", "post")])
    info = {"scenario_id": "case", "ruleset_id": "coc7", "dialogue_epoch": "e1"}
    save_room_info(tmp_path, info)
    state = state_store.normalize_narrative_state({"location": "inn", "flags": {"open": True}})
    state_store.save_narrative_state(tmp_path, state)
    state_store.write_keyframe(tmp_path, state, reason="scenario_start")
    rt = NarrativeRuntime(bundle=bundle, narrative=state, index=build_index(bundle), room_dir=tmp_path,
                          room_info=load_room_info(tmp_path))
    ctx = AgentRequestContext(room_id="temp", room_dir=tmp_path, user_id=1, tool_state={"scene_actor": "1"})
    kp_world.prepare(rt, ctx)
    return rt, ctx


def _schedule(ctx, **args):
    default = dict(npc="张三", target="邮局", action="move", basis="十分钟后去邮局", after_minutes=10)
    return kp_world.plan_npc({**default, **args}, ctx)


def _elapse(rt, text="【旁白】十分钟后，雨停了。", turn="t1"):
    CaseRecord(rt, 1).commit("等一会儿", text, turn)
    kp_world.advance(rt)


def test_timed_move_once_and_ledger_replay(world):
    rt, ctx = world
    assert _schedule(ctx)["scheduled"]
    assert _schedule(ctx)["duplicate"]
    _elapse(rt, "【旁白】过了五分钟，雨还没停。")
    assert rt.narrative["world_plans"]["jack"]["status"] == "pending"
    assert "邮局" not in kp_world.prepare(rt, ctx)
    _elapse(rt, "【旁白】五分钟后，雨停了。", "t2")
    _elapse(rt, turn="t2")
    assert "邮局" not in kp_world.prepare(rt, ctx)
    for state in [state_store.load_narrative_state(rt.room_dir), state_store.replay_narrative(rt.room_dir)]:
        assert state["world_plans"]["jack"]["status"] == "done"
        assert state["npc_state"]["jack"]["location"] == "post"
        assert state["location"] == "inn" and not state["visit_log"]
        assert state["clock"]["story_minutes"] == 10
    events = ledger.read_ledger_events(rt.room_dir)
    assert len([e for e in events if e["payload"].get("step") == "execute"]) == 1
    assert "十分钟后去邮局" not in str(events)


def test_requires_script_or_confirmed_history_and_visible_open_route(world):
    rt, ctx = world
    ctx.tool_state["world_history"] = [{"role": "user", "content": "李四十分钟后去邮局"}]
    assert "error" in _schedule(ctx, npc="李四", basis="李四十分钟后去邮局")
    assert "error" in _schedule(ctx, target="农田", after_minutes=30, basis="半小时后去农田")
    assert "error" in _schedule(ctx, requires_flag="unknown")
    assert "error" in _schedule(ctx, npc="我")
    ctx.tool_state["world_history"] = [{"role": "assistant", "content": "如果不下雨，李四十分钟后去邮局。"}]
    assert "error" in _schedule(ctx, npc="李四", basis="李四十分钟后去邮局")
    ctx.tool_state["world_history"][0]["content"] = "李四十分钟后去邮局。"
    assert _schedule(ctx, npc="李四", basis="李四十分钟后去邮局")["scheduled"]


def test_capture_then_release_still_interrupts_schedule(world):
    rt, ctx = world
    assert _schedule(ctx)["scheduled"]
    for kind in ["capture", "release"]:
        rt.record({"kind": "action", "source": "system",
                   "consequence": dict(kind=kind, actor="1", target="jack", location="inn",
                                       card="c1", detail="", success=True)})
    _elapse(rt)
    for state in [rt.narrative, state_store.replay_narrative(rt.room_dir)]:
        assert state["world_plans"]["jack"]["status"] == "cancelled"
        assert state["npc_state"]["jack"]["location"] == "inn"


def test_warning_and_guard_do_not_give_items_or_leak_future(world):
    rt, ctx = world
    assert _schedule(ctx, action="warn", target="李四", basis="次日通知李四", next_day=True, after_minutes=None)["scheduled"]
    _elapse(rt, "【NPC：张三】次日清晨。")
    assert "戒心" not in kp_world.prepare(rt, ctx)
    _elapse(rt, "【旁白】次日清晨，天亮了。", "t2")
    note = kp_world.prepare(rt, ctx)
    assert "已有戒心" in note and "李四" not in note
    assert _schedule(ctx, action="guard", target="登记簿", basis="五分钟后看守登记簿", after_minutes=5)["scheduled"]
    _elapse(rt, "五分钟后，雨停了。", "t3")
    assert "正在看守登记簿" in kp_world.prepare(rt, ctx)
    assert not rt.narrative.get("revealed_clues") and not rt.narrative.get("visited_objects")


def test_console_time_only_settles_on_confirmed_advance(world, monkeypatch):
    rt, ctx = world
    save_room_info(rt.room_dir, dict(rt.room_info, house_rules={"coc7_game_clock": True}))
    monkeypatch.setattr(NarrativeRuntime, "load", lambda _: rt)
    assert _schedule(ctx)["scheduled"]
    _elapse(rt)
    opts = dict(room_dir=rt.room_dir, room_id=ctx.room_id, actor_rank=3, config_dir=rt.room_dir)
    assert handle_room_time_command(["advance", "1h"], **opts)[0]
    assert rt.narrative["world_plans"]["jack"]["status"] == "pending"
    assert handle_room_time_command(["advance", "1h", "yes"], **opts)[0]
    assert rt.narrative["world_plans"]["jack"]["status"] == "done"


def test_no_phantom_time_from_uncertain_or_future_claims():
    assert time_change({}, "【旁白】十分钟后他会抵达。次日他可能来。") == {}
    assert time_change({}, "【NPC：张三】过了十分钟，雨才停。") == {}
    assert time_change({}, "【旁白】过了十分钟，风停了。半小时后，门开了。")["story_minutes"] == 40


def test_interrupted_precondition_cannot_revive(world):
    rt, ctx = world
    assert "error" in _schedule(ctx, after_minutes=1)
    assert _schedule(ctx, requires_flag="open")["scheduled"]
    for value in (False, True):
        rt.record({"kind": "flag", "name": "open", "value": value})
    _elapse(rt)
    assert rt.narrative["world_plans"]["jack"]["status"] == "cancelled"
    assert not rt.narrative["npc_state"]


def test_directly_controlled_npc_cannot_be_teleported_or_hidden(world):
    rt, ctx = world
    rt.record({"kind": "action", "source": "system",
               "consequence": dict(kind="capture", actor="1", target="jack", location="inn",
                                   card="c1", detail="", success=True)})
    assert "error" in _schedule(ctx)
    rt.record({"kind": "attitude", "npc_id": "jack", "location": "post", "visible": False,
               "following": "2", "delta": -1})
    jack = rt.narrative["npc_state"]["jack"]
    assert jack["attitude"] == -1 and jack["location"] == "inn"
    assert not jack.get("following") and jack.get("visible") is not False


def test_split_party_gets_only_own_arrival_and_ambush(world):
    rt, ctx = world
    rt.record({"kind": "state_patch", "patch": {"party_locations": {"1": "inn", "2": "post"},
                                                 "party_split": True}})
    rt.record({"kind": "action", "source": "system",
               "consequence": dict(kind="ambush", actor="2", target="jack", location="post",
                                   card="c2", detail="", success=True)})
    assert _schedule(ctx)["scheduled"]
    _elapse(rt)
    home = kp_world.prepare(rt, ctx)
    assert "邮局" not in home and "设伏" not in home and "张三" not in home
    ctx2 = AgentRequestContext(room_id="temp", room_dir=rt.room_dir, user_id=2, tool_state={"scene_actor": "2"})
    rt.narrative["location"] = "post"
    there = kp_world.prepare(rt, ctx2)
    assert "设伏" in there and "张三" not in there and "旅馆" not in there
    assert state_store.load_narrative_state(rt.room_dir)["location"] == "inn"
    ctx2.tool_state["scene_detail"] = "后屋"
    assert "设伏" not in kp_world.prepare(rt, ctx2)


def test_clock_correction_and_stale_branch_cannot_fire(world):
    from datetime import timedelta
    rt, ctx = world
    save_room_info(rt.room_dir, dict(rt.room_info, house_rules={"coc7_game_clock": True}))
    initial = room_clock.advance_clock(rt.room_dir, hours=1)
    assert _schedule(ctx)["scheduled"]
    later = room_clock.parse_moment(initial["current"]) + timedelta(days=2)
    room_clock.correct_clock(rt.room_dir, room_clock.format_moment(later), reason="修正开局")
    kp_world.advance(rt)
    assert rt.narrative["world_plans"]["jack"]["status"] == "pending"
    save_room_info(rt.room_dir, dict(load_room_info(rt.room_dir), dialogue_epoch="e2"))
    room_clock.advance_clock(rt.room_dir, hours=1)
    kp_world.advance(rt)
    assert "error" in _schedule(ctx)
    rt.room_info = load_room_info(rt.room_dir)
    kp_world.advance(rt)
    assert rt.narrative["world_plans"]["jack"]["status"] == "cancelled"
    assert not rt.narrative["npc_state"]
