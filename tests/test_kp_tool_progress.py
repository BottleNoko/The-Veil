"""Regression cases for scene rereads and failed tools in the KP turn loop."""
import json
from copy import deepcopy

import pytest

from trpg_server.agents.context import AgentRequestContext
from trpg_server.agents.profiles import AgentProfile
from trpg_server.agents.runtime import run_agent_completion
from trpg_server.agents.tools.base import AgentTool, ToolRegistry

SCENE = "room.get_scenario_context"
PAGE = "room.get_scenario_module"
ROLL = "check.roll_room_check"
MOVE = "narrative.move_to_location"


def run(rounds, *, handler=None, context=None, **options):
    context = context or AgentRequestContext(room_id="room-1")
    executed = []
    requests = []

    def execute(name, args, ctx):
        executed.append((name, args))
        return handler(name, args, ctx) if handler else {"payload": args, "excerpt": "柜台后的电话"}

    def ask(payload):
        index = len(requests)
        requests.append(deepcopy(payload))
        answer = {"role": "assistant", "content": "承接上文。"}
        if "tools" in payload and index < len(rounds):
            answer.update(content="", tool_calls=[
                {"id": f"call-{index}-{j}", "type": "function",
                 "function": {"name": name, "arguments": args if isinstance(args, str) else json.dumps(args)}}
                for j, (name, args) in enumerate(rounds[index])
            ])
        return {"choices": [{"message": answer}], "usage": {"total_tokens": 17}}

    names = [SCENE, PAGE, ROLL, MOVE]
    registry = ToolRegistry([AgentTool(
        name=name, description="tool", parameters={"type": "object", "properties": {}},
        handler=lambda args, ctx, n=name: execute(n, args, ctx)) for name in names])
    result = run_agent_completion(
        requester=ask, base_payload={"model": "fake", "messages": [{"role": "user", "content": "go"}]},
        profile=AgentProfile(id="kp", name="KP", prompt="prompt", tool_names=names),
        registry=registry, context=context, **options)
    assert result.content == "承接上文。" and result.token_count == len(requests) * 17
    assert not result.rounds_exhausted and not result.notice
    assert context.tool_state["agent_request_rounds"] == len(requests)
    assert context.tool_state["tool_call_trace"] == [n for n, _ in executed]
    return executed, requests


def test_six_identical_scene_reads_collapse_to_one_execution_and_one_copy():
    first = (SCENE, {"scene_id": "postal", "max_items": 3})
    repeated = (SCENE, '{"max_items":3,"scene_id":"postal"}')
    ctx = AgentRequestContext(room_id="room-1")
    executed, requests = run([[first]] + [[repeated]] * 5, context=ctx)
    assert executed == [first] and ctx.tool_state["tool_reuse_count"] == 2
    assert len(requests) == 4 and "tools" not in requests[-1]
    replies = [m for m in requests[-1]["messages"] if m["role"] == "tool"]
    assert len(replies) == 3 and sum("柜台后的电话" in m["content"] for m in replies) == 1
    assert "柜台后的电话" in replies[-1]["content"]


@pytest.mark.parametrize("kind", ["error", "empty", "changed_query_same_result"])
def test_failed_movement_and_no_result_queries_are_bounded(kind):
    def respond(name, args, ctx):
        if kind == "error":
            return {"error": "地点不存在"}
        return {"matches": ["柜台"] if kind == "changed_query_same_result" else [], "triggers": []}

    rounds = [[(MOVE, {"id": "missing"})] if kind == "error" else
              [(SCENE, {"query": str(i)})] for i in range(6)]
    executed, requests = run(rounds, handler=respond)
    assert len(executed) == (3 if kind == "changed_query_same_result" else 2)
    assert "tools" not in requests[-1] and "不得写成已发生" in requests[-1]["messages"][-1]["content"]


def test_pages_checks_and_state_changes_keep_working_in_same_turn():
    scene = (SCENE, {"scene_id": "postal"})
    pages = [(PAGE, {"module_id": "postal", "offset": i * 1200}) for i in range(3)]
    checks = [(ROLL, {"skill": "聆听"}), (ROLL, {"skill": "侦查"})]
    move = (MOVE, {"id": "office"})
    executed, requests = run([[scene, scene], *[[p] for p in pages], checks, [scene, move, scene]])
    assert executed == [scene, *pages, *checks, scene, move, scene]
    assert "tools" in requests[-1]


def test_another_players_move_invalidates_scene_cache(tmp_path):
    ctx = AgentRequestContext(room_id="room-1", room_dir=tmp_path)

    def respond(name, args, context):
        (tmp_path / "state.json").write_text('{"active_scene_id":"postal"}')
        return {"active_scene_id": "postal"}

    scene = (SCENE, {})
    executed, _ = run([[scene], [scene]], context=ctx, handler=respond)
    assert executed == [scene, scene]


def test_dedupe_opt_out_honored():
    scene = (SCENE, {})
    executed, _ = run([[scene]] * 5, dedupe_tool_calls=False)
    assert executed == [scene] * 5
