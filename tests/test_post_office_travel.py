"""仅复现公开街区及行动口令，不依赖剧本压缩包、存档或模型。"""
from dataclasses import replace

import pytest

from test_narrative_tools import _context
from trpg_server.agents import scene_travel as travel
from trpg_server.agents.narrative.model import NarrativeBundle, NarrativeEdge, NarrativeNode
from trpg_server.agents.narrative.runtime import NarrativeRuntime
from trpg_server.agents.narrative.state_store import save_narrative_state
from trpg_server.agents.narrative.store import save_bundle


def _town():
    locations = {
        "104": "313 房", "103": "杜汉姆酒店大堂", "102": "雪中的主街",
        "105": "邮局", "106": "《公报》报社",
    }
    links = [("103", "104"), ("102", "103"), ("102", "105"), ("102", "106")]
    return NarrativeBundle(
        scenario_id="s1", topology="hybrid", topology_source="author",
        nodes=[NarrativeNode(id=k, title=v, kind="location") for k, v in locations.items()],
        edges=[NarrativeEdge(id=f"{a}-{b}", type="adjacent", from_id=a,
                             to_id=b, bidirectional=True) for a, b in links],
    )


@pytest.fixture
def ctx(tmp_path):
    c = _context(tmp_path)
    c.user_id, c.tool_state = 1, {"verified_actions": []}
    members = [{"user_id": i, "character_card": {"name": name}}
               for i, name in enumerate(("甲", "乙", "丙"), 1)]
    c.room_info = lambda: {"scenario_id": "s1", "members": members}
    save_bundle(c.scenarios_dir / "s1", _town())
    save_narrative_state(c.room_dir, {
        "location": "104", "party_locations": {"1": "104", "2": "104", "3": "104"},
    })
    return c


@pytest.mark.parametrize(("text", "target"), [
    ("从酒店走到邮局去", "105"),
    ("三个人一起出发去邮局打听消息", "105"),
    ("去邮局", "105"),
    ("先去主街把，上街看看", "102"),
    ("去报社", "106"),
])
def test_named_trip_only_moves_the_speaker(ctx, text, target):
    travel.prepare_trip(ctx, text)
    runtime = NarrativeRuntime.load(ctx)
    assert runtime.location_id == target
    assert runtime.narrative["party_locations"] == {"1": target, "2": "104", "3": "104"}
    assert ctx.tool_state.get("kp_moved") and not ctx.tool_state.get("travel_block")


@pytest.mark.parametrize("text", ["从酒店去邮局怎么走", "问前台去邮局的路线", "先不去邮局"])
def test_question_or_negative_does_not_move(ctx, text):
    travel.prepare_trip(ctx, text)
    runtime = NarrativeRuntime.load(ctx)
    assert runtime.location_id == "104"
    assert runtime.narrative["party_locations"] == {"1": "104", "2": "104", "3": "104"}
    assert not ctx.tool_state.get("travel_block")


def _confirmed_actions():
    return [
        {"uid": "1", "content": "去邮局", "place": "place:邮局"},
        {"uid": "2", "content": "我跟甲一起", "place": "@follow"},
    ]


def test_only_confirmed_companions_move(ctx):
    ctx.tool_state["verified_actions"] = _confirmed_actions()
    travel.prepare_trip(ctx, "【联合行动】去邮局")
    runtime = NarrativeRuntime.load(ctx)
    assert runtime.location_id == "105"
    assert runtime.narrative["party_locations"] == {"1": "105", "2": "105", "3": "104"}


def test_split_companion_cannot_be_pulled_across_town(ctx):
    positions = {"1": "104", "2": "106", "3": "104"}
    save_narrative_state(ctx.room_dir, {
        "location": "106", "party_locations": positions, "party_split": True,
    })
    ctx.tool_state["verified_actions"] = _confirmed_actions()
    travel.prepare_trip(ctx, "【联合行动】去邮局")
    runtime = NarrativeRuntime.load(ctx)
    assert runtime.location_id == "104"
    assert runtime.narrative["party_locations"] == positions
    assert ctx.tool_state.get("travel_block")


@pytest.mark.parametrize("obstacle", ["gate", "hidden_edge", "hidden_node", "on_enter", "trigger"])
def test_blocked_trip_explains_next_step_without_spoilers(ctx, obstacle):
    graph = _town()
    if obstacle == "gate":
        graph.edges[1] = replace(graph.edges[1], hard=True, condition={"clue": "private_clue"})
    elif obstacle == "hidden_edge":
        graph.edges[1] = replace(graph.edges[1], visibility="hidden")
    elif obstacle == "hidden_node":
        graph.nodes[2] = replace(graph.nodes[2], visibility="hidden", title="未公开的主街")
    elif obstacle == "on_enter":
        graph.nodes[2] = replace(graph.nodes[2], on_enter=[{"action": "private_event"}])
    else:
        graph.triggers = [{"id": "private_trigger", "binding": {"kind": "enter", "location_id": "102"}}]
    save_bundle(ctx.scenarios_dir / "s1", graph)
    travel.prepare_trip(ctx, "去邮局")
    runtime = NarrativeRuntime.load(ctx)
    assert runtime.location_id == "104"
    assert runtime.narrative["party_locations"] == {"1": "104", "2": "104", "3": "104"}
    assert "105" not in runtime.narrative.get("visit_log", [])
    hint = ctx.tool_state["travel_block"]
    assert any(word in hint for word in ("酒店大堂", "不能直达", "无法直达", "通行条件", "需要先", "不相邻"))
    assert not any(word in hint for word in ("private_", "未公开的主街", "102", "102-103", "触发器"))


@pytest.mark.parametrize("text", ["我不跟", "我不想跟", "我跟着你可以吗？", "能不能带上我", "我等会再跟"])
def test_no_consent_to_travel(text):
    from trpg_server.room_ops.joint_turns import classify
    assert classify(text) != "@follow"


@pytest.mark.parametrize("event", ["combat", "chase", "room_chase"])
def test_travel_waits_for_active_encounter_but_not_finished_one(ctx, event):
    from trpg_server.agents.room_state import mutate_room_state
    info = ctx.room_info()
    ctx.room_info = lambda: info
    for active in (True, False):
        ctx.tool_state = {}
        if event == "room_chase":
            info["chase"] = {"active": active}
        else:
            mutate_room_state(ctx.room_dir, lambda data: data.update({event: {"active": active}}))
        runtime = travel.prepare_trip(ctx, "去邮局")
        assert runtime.location_id == ("104" if active else "105")
        assert bool(ctx.tool_state.get("travel_block")) == active


def test_unknown_authored_venue_and_alternate_path(ctx):
    graph = _town()
    graph.nodes[3] = replace(graph.nodes[3], title="老约翰印刷所")
    graph.edges[2] = replace(graph.edges[2], visibility="hidden")
    graph.edges.append(NarrativeEdge(id="106-105", from_id="106", to_id="105"))
    save_bundle(ctx.scenarios_dir / "s1", graph)
    runtime = travel.prepare_trip(ctx, "前往老约翰印刷所")
    assert runtime.location_id == "105"
    assert ctx.tool_state["travel_via"] == ["杜汉姆酒店大堂", "雪中的主街", "《公报》报社"]


def test_no_move_through_hidden_destination_or_leak(ctx):
    graph = _town()
    graph.nodes[3] = replace(graph.nodes[3], visibility="hidden", title="邮局：内部密室")
    save_bundle(ctx.scenarios_dir / "s1", graph)
    runtime = travel.prepare_trip(ctx, "去邮局")
    assert runtime.location_id == "104"
    assert "内部密室" not in ctx.tool_state["travel_block"]


def test_direct_gate_explains_without_revealing_key(ctx):
    graph = _town()
    graph.edges[0] = replace(graph.edges[0], hard=True, condition={"clue": "private_key"})
    save_bundle(ctx.scenarios_dir / "s1", graph)
    runtime = travel.prepare_trip(ctx, "前往酒店大堂")
    assert runtime.location_id == "104"
    assert "通行条件" in ctx.tool_state["travel_block"]
    assert "private_key" not in ctx.tool_state["travel_block"]
