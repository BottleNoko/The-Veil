"""上局发生的问路、误入幻境、手动拒绝转场等情况；仅使用模拟房间。"""
from dataclasses import replace

import pytest

from test_scene_travel import ctx, graph
from trpg_server.agents import kp_continuity as kp, scene_travel as travel
from trpg_server.agents.narrative.runtime import NarrativeRuntime
from trpg_server.agents.narrative.state_store import load_narrative_state, replay_narrative
from trpg_server.agents.narrative.store import save_bundle
from trpg_server.agents.tools.narrative import move_to_location


@pytest.mark.parametrize("text", [
    "去客栈怎么走", "去酒馆找格雷要多久", "怎么去饮槟酒馆", "从哪去客栈",
    "我想回忆去客栈的事", "去酒馆的路", "可以去酒馆吗", "去客栈多久",
    "询问格雷先生的位置并一起前往", "问凯文怎么去酒馆", "去酒馆还是去客栈？",
])
def test_no_move_for_query(ctx, text):
    travel.prepare_trip(ctx, text)
    assert not ctx.tool_state.get("travel_block")
    assert kp.route(text) == "stay"
    ctx.tool_state.update(kp_route=kp.route(text))
    assert not move_to_location({"location": "pub"}, ctx)["moved"]
    assert load_narrative_state(ctx.room_dir)["location"] == "train"


def test_actor_at_inn_and_others_on_train(ctx):
    b = replace(graph(), topology="hub")
    b.nodes[4] = replace(b.nodes[4], title="安心客栈大堂：初遇凯文")
    b.nodes[5] = replace(b.nodes[5], title="安心客栈晨间：少女尸变")
    save_bundle(ctx.scenarios_dir/"s1", b)
    travel.prepare_trip(ctx, "去客栈找凯")
    assert ctx.tool_state["kp_arrival"] == "安心客栈大堂"
    ctx.tool_state = {}
    runtime = travel.prepare_trip(ctx, "等到第二天早上")
    assert runtime.location_id == "inn"
    assert not kp.inquiry_guard("询问凯文", runtime, 1)
    assert kp.inquiry_guard("询问凯文", runtime, 2)
    for line in ["【旁白】你们又回到了列车幻境。", "甲发现自己站在列车幻境里。",
                 "【KP说明】当前叙事场景指针卡在列车幻境，转场被拒绝。"]:
        text, flags = kp.review(line, "问凯文", [], b, runtime.narrative, "standard",
                                stationary=True, runtime=runtime)
        assert flags and "幻境" not in text
    flashback = "【旁白】你想起昨天回到列车幻境的瞬间。"
    assert not travel.arrival_conflict(flashback, runtime)
    assert not travel.arrival_conflict("乙仍在列车幻境。甲站在客栈大堂。", runtime)
    assert travel.arrival_conflict("乙又回到了客栈大堂。", runtime)
    ctx.tool_state = {}
    travel.prepare_trip(ctx, "去酒馆找格雷")
    state = replay_narrative(ctx.room_dir)
    assert state["party_locations"] == {"甲": "pub", "2": "train", "3": "train"}
    assert state["visit_log"] == ["inn", "pub"]


def test_reuse_only_verified_group(ctx, monkeypatch):
    from trpg_server.room_ops import joint_turns
    monkeypatch.setattr(joint_turns, "claim_group", lambda *a: pytest.fail("group already claimed"))
    ctx.tool_state["verified_actions"] = [
        {"uid": "1", "content": "去客栈", "place": "place:客栈"},
        {"uid": "2", "content": "我跟甲一起", "place": "@follow"},
    ]
    travel.prepare_trip(ctx, "【联合行动】去酒馆", ["a", "b"])
    assert load_narrative_state(ctx.room_dir)["party_locations"] == {"甲": "inn", "2": "inn", "3": "train"}


def test_unknown_location_keeps_venue_and_hides_metadata(ctx):
    for _ in range(2):
        ctx.tool_state = {}
        runtime = travel.prepare_trip(ctx, "去西蒙家")
        assert runtime.location_id == "train"
        hint = ctx.tool_state["travel_block"]
        assert "原处" in hint and "场景" not in hint and "幻境" not in hint


def test_indirect_inquiry_cannot_move_absent_npc(ctx):
    from trpg_server.agents.tools.narrative import update_npc_state
    travel.prepare_trip(ctx, "去客栈")
    ctx.tool_state = {"kp_route": "stay"}
    ctx.request_content = "向凯文打听格雷在哪里"
    result = update_npc_state({"npc": "格雷", "location": "inn", "visible": True}, ctx)
    assert "error" in result
    runtime = NarrativeRuntime.load(ctx)
    assert kp.inquiry_guard("问格雷", runtime, 1)
    assert "gray" not in runtime.narrative["npc_state"]


def test_skip_only_empty_transit_nodes(ctx):
    b = graph()
    b.nodes[2] = replace(b.nodes[2], on_reenter=[{"action": "trigger"}])
    save_bundle(ctx.scenarios_dir/"s1", b)
    travel.prepare_trip(ctx, "去酒馆找格雷")
    assert "travel_block" in ctx.tool_state
    assert load_narrative_state(ctx.room_dir)["location"] == "train"


@pytest.mark.parametrize("public", [True, False])
def test_multi_hop_within_town(ctx, public):
    from trpg_server.agents.narrative.model import NarrativeNode
    b = graph()
    b.nodes = [replace(n, parent="town") if n.kind == "location" else n for n in b.nodes]
    b.nodes.append(NarrativeNode(id="town", title="小镇", kind="area",
                                 visibility="public" if public else "hidden"))
    save_bundle(ctx.scenarios_dir/"s1", b)
    runtime = travel.prepare_trip(ctx, "去酒馆找格雷")
    assert runtime.location_id == ("pub" if public else "train")
    assert travel.open_route(runtime, runtime.node("inn")) == public
