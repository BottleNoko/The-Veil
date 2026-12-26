"""Mock the provider, exercise the real turn loop and game tool boundaries."""
from types import SimpleNamespace

import pytest

from trpg_server.agents import kp_agency, kp_findings
from trpg_server.agents.profiles import AgentProfile
from trpg_server.agents.runtime import run_agent_completion
from trpg_server.agents.tools.base import ToolRegistry, AgentTool
from trpg_server.agents.tools.interlude import request_interlude_tool
from trpg_server.room_rules import load_room_info


def _response(text, call=False):
    result = {"role": "assistant", "content": text}
    if call:
        result["tool_calls"] = [{"type": "function", "id": "real-roll", "function": {
            "name": "check_roll_room_check", "arguments": '{"skill":"说服"}'}}]
    return {"choices": [{"message": result}], "usage": {"prompt_tokens": 10, "completion_tokens": 3}}


def _play(replies, fact=None, ok=True):
    dice = []
    calls = []
    def check(*args):
        dice.append(33)
        return {"roll": 33, "success": ok, "skill": "说服", "visible_message": {"type": "dice", "content": "33"}}

    def requester(payload):
        calls.append(payload)
        answer = replies[len(calls)-1]
        if isinstance(answer, Exception):
            raise answer
        return answer

    tool = AgentTool("check.roll_room_check", "test", {}, check)
    profile = AgentProfile("kp", "KP", "", tool_names=[tool.name])
    ctx = SimpleNamespace(tool_state={"review_investigation": True, "authorized_fact": fact}, user_id=1)
    result = run_agent_completion(requester, {"messages": [{"role": "user", "content": "调取交班记录"}]},
                                  profile, ToolRegistry([tool]), ctx)
    return result, dice, calls


def test_one_prose_only_repair_preserves_result_and_usage():
    result, dice, calls = _play([_response("", True), _response("你到底想知道什么？"),
                                 _response("“我只值到七点。”店主把签着名字的交班页推了过来。")])
    assert len(calls) == 3 and dice == [33]
    assert "交班页" in result.content and "tools" not in calls[-1] and "tool_choice" not in calls[-1]
    assert len(result.tool_messages) == 1 and result.token_count == 39
    assert any(m["role"] == "tool" and "33" in m["content"] for m in calls[-1]["messages"])


@pytest.mark.parametrize("second", [_response("", True), _response("说服成功。"), TimeoutError()])
def test_bad_rewrite_cannot_reroll_or_advance_state(second):
    result, dice, calls = _play([_response("", True), _response("说服成功。"), second])
    assert len(calls) == 3 and dice == [33]
    assert "无需重投" in result.content and not result.error and len(result.tool_messages) == 1


@pytest.mark.parametrize("fact,bad,good", [
    ("我侦查成功", "请再投一次侦查检定。", "墙上有明显刮痕。"),
    ("比尔理解了这段证词", "我从没听说过这件事。", "我会核对登记时间。"),
    ("开启战斗轮", "战斗轮正式开始。", "沙滩上响起急促的脚步声。"),
])
def test_authorized_fact_review(fact, bad, good):
    result, dice, calls = _play([_response(bad), _response(good)], {"text": fact})
    assert result.content == good and not dice and len(calls) == 2


@pytest.mark.parametrize("ok,text", [(True, "店主证实了当天的值班人。"), (False, "你到底想知道什么？")])
def test_no_extra_request_for_normal_result_or_failure(ok, text):
    result, dice, calls = _play([_response("", True), _response(text)], ok=ok)
    assert result.content == text and len(calls) == 2 and dice == [33]


def test_privacy_and_other_actions():
    rows = [{"label": "侦察", "outcome": {"success": True}}]
    assert not kp_findings.review({"private_used": True, "rolled_checks": rows}, "没有发现。")
    assert not kp_findings.review({"rolled_checks": rows * 2}, "没有发现。")
    assert not kp_findings.review({"rolled_checks": rows}, "窗台内侧没有脚印，可以排除从这扇窗进来。")
    assert kp_findings.review({"rolled_checks": rows}, "侦查成功。")
    assert kp_agency.asks_for_progress("帮我过剧情")
    assert kp_agency.asks_for_progress("推进结局")


def test_end_request_keeps_one_proposal_until_manager_approves(tmp_path):
    from test_room_interlude import _write_room
    folder, _ = _write_room(tmp_path)
    ctx = SimpleNamespace(room_dir=folder, user_id=1, tool_state={})
    first = request_interlude_tool({"reason": "结局"}, ctx)
    ctx.tool_state.clear()
    second = request_interlude_tool({"reason": "推进结局"}, ctx)
    assert ctx.tool_state.get("interlude_proposed") and "等待" in second["message"]
    assert load_room_info(folder)["interlude_request"]["id"] == first["request"]["id"]


def _investigation(skill="侦察", success=True):
    return {"rolled_checks": [{"label": skill, "outcome": {"success": success}}]}


@pytest.mark.parametrize("text", [
    "【旁白】侦查检定成功。海风呼啸，海浪拍打着礁石。",
    "雨一直下，四周一片寂静。",
    "你仔细检查了一番，却什么也没发现。",
    "侦察成功。请重新投一次侦查检定。",
    "【旁白】你似乎发现了什么。你要做什么？",
    "你通过了侦查检定，但没有发现任何新的线索。",
    "侦查检定失败。",
])
def test_repair_when_no_investigation_result_remains(text):
    issue = kp_findings.review(_investigation(), text)
    assert issue and "范围" in issue and "编造" in issue
    assert not kp_findings.review(_investigation(success=False), text)


@pytest.mark.parametrize("text", [
    "在能看清的沙地上，你没有发现任何新的脚印。",
    "海风呼啸，海浪拍打着礁石。礁石背面有一根绳子。",
    "你检查了门的两面，没有发现任何线索。",
    "【旁白】四周一片寂静，只有楼下传来脚步声。",
    "海浪拍打着礁石，只有第三块没有溅起水花。",
    "你看到两枚生锈的铁钉。请重新投一次侦查检定。",
])
def test_accept_evidence_and_scoped_negative_results(text):
    assert not kp_findings.review(_investigation(), text)


def test_keep_answers_that_include_a_follow_up_question():
    state = _investigation("说服")
    assert kp_findings.review(state, "【NPC:店主】“你到底想知道什么？”")
    assert kp_findings.review(state, "店主反问：“你到底想知道什么？”")
    assert not kp_findings.review(state, "【NPC:店主】“他六点就走了。你到底想知道什么？”")
    assert not kp_findings.review(_investigation("聆听"), "海浪拍打着礁石。")


def test_scenic_prose_is_repaired_at_tool_limit_without_a_second_roll():
    replies = iter([_response("", True), _response("海风呼啸，四周一片寂静。"),
                    _response("店主说他只值班到七点。")])
    calls, rolls = [], []

    def request(payload):
        calls.append(payload)
        return next(replies)

    def check(*args):
        rolls.append(33)
        return {"roll": 33, "success": True, "skill": "说服", "visible_message": {"type": "dice", "content": "33"}}

    tool = AgentTool("check.roll_room_check", "test", {}, check)
    ctx = SimpleNamespace(tool_state={"review_investigation": True}, user_id=1)
    result = run_agent_completion(request, {"messages": []}, AgentProfile("kp", "KP", "", tool_names=[tool.name]),
                                  ToolRegistry([tool]), ctx, max_tool_rounds=0)
    assert result.rounds_exhausted and result.content == "店主说他只值班到七点。"
    assert rolls == [33] and len(result.tool_messages) == 1
    assert len(calls) == ctx.tool_state["agent_request_rounds"] == 3
    assert result.token_count == 39 and "tools" not in calls[-1]
