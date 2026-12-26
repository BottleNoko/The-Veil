"""Normal skill checks, through the agent and the physical dice handshake."""

import json

import pytest

from test_kp_reply_quotes import ask, room, say
from trpg_server import room_rules
from trpg_server.agents import player_roll, runtime, turn_pipeline
from trpg_server.agents.context import AgentRequestContext
from trpg_server.agents.hint_guard import strip_reroll_requests
from trpg_server.agents.profiles import AgentProfile
from trpg_server.agents.tools import dice
from trpg_server.agents.tools.base import ToolRegistry, to_api_tool_name


ROOM = "check.roll_room_check"
RAW = "dice.roll_coc_check"
CHECK = {"player_name": "韩川", "skill": "侦查", "reason": "窗台上的痕迹被雨水冲淡了"}


@pytest.fixture
def table(room, monkeypatch):
    info = room_rules.load_room_info(room.directory)
    for member in info["members"]:
        member["character_card"].update(
            rulesetId="coc7", attributes={"DEX": 75},
            skills=[{"name": "侦察", "value": 75}, {"name": "心理学", "value": 30}])
    room_rules.save_room_info(room.directory, info)
    room.ctx = AgentRequestContext(room_dir=room.directory, room_id="r-1", user_id=1, tool_state={
        "dice_reroll_mode": "off", "player_dice_roll": True, "dice_animation_level": "3d",
        "dice_physics_results": True, "no_dedupe_tools": {ROOM, RAW},
    })
    room.requests, room.finished = [], []
    room.faces = [5, 8, 4]
    room.on_begin = None
    room.replays = []

    def broadcast(event, payload):
        if event != "player_dice_request":
            return
        room.requests.append(payload)
        key = payload["room_id"], payload["request_id"], payload["roller"]["user_id"]
        _, started = player_roll.begin_roll(*key)
        if room.on_begin:
            room.on_begin(key)
        faces = room.faces[:len(payload["plan"]["groups"])]
        _, submitted = player_roll.submit_faces(*key, faces)
        room.replays.append(player_roll.submit_faces(*key, [1, 2]))
        _, done = player_roll.complete_roll(*key)
        room.finished.append((started, submitted, done))

    monkeypatch.setattr(player_roll, "_BROADCASTER", broadcast)
    monkeypatch.setattr(player_roll, "wait_timeout_seconds", lambda ctx: 1)
    monkeypatch.setattr(dice, "_should_wait_for_player", lambda *args: True)
    monkeypatch.setattr(dice, "_should_wait_for_visual_roll", lambda *args: True)
    return room


class Script:
    def __init__(self, *rounds):
        self.rounds = iter(rounds)
        self.replies = []
        self.count = 0
        self.text = "窗外传来脚步声。"

    def __call__(self, payload):
        self.replies = [json.loads(m["content"]) for m in payload["messages"] if m["role"] == "tool"]
        calls = []
        for tool, args in next(self.rounds, []):
            self.count += 1
            calls.append({"id": f"call{self.count}", "type": "function", "function": {
                "name": to_api_tool_name(tool), "arguments": json.dumps(args)}})
        message = {"role": "assistant", "content": self.text}
        if calls:
            message.update(tool_calls=calls, content="")
        return {"choices": [{"message": message}]}


def run(ctx, *rounds):
    script = Script(*rounds)
    tools = [dice.ROLL_ROOM_CHECK_TOOL, dice.ROLL_COC_CHECK_TOOL, dice.ROLL_DICE_TOOL]
    result = runtime.run_agent_completion(
        requester=script, base_payload={"model": "fake", "messages": [{"role": "user", "content": "查看窗台"}]},
        profile=AgentProfile(id="kp", name="KP", prompt="prompt", tool_names=[t.name for t in tools]),
        registry=ToolRegistry(tools), context=ctx, dedupe_tool_calls=False)
    return result, script.replies


@pytest.mark.parametrize("fields", [
    {"adjustment": "屋内昏暗"}, {"correction": "仔细观察"}, {"adjustment": "+10 视野好"},
    {"adjustment": True}, {"adjustment": "+5", "correction": "-5"}, {"reason": 10},
    {"difficulty": "未知"}, {"skill": "不存在的技能"}, {"player_name": "无人"},
    {"bonus_dice": "有奖励"}, {"penalty_dice": -1}, {"critical_threshold": 110},
])
def test_invalid_room_parameters_never_open_a_table(table, fields):
    result = dice.execute_roll_room_check({**CHECK, **fields}, table.ctx)
    assert result.get("error")
    assert not table.requests


@pytest.mark.parametrize("fields", [
    {"target": 101}, {"target": 0}, {"target": 12.5}, {"target": True}, {"skill": ""},
    {"adjustment": "光线不好"}, {"difficulty": "未知"}, {"skill": 9}, {"difficulty": False},
])
def test_invalid_manual_target_never_opens_a_table(table, fields):
    result = dice.execute_roll_coc_check({"skill": "心理学", "target": 75, "reason": "判断证人是否在回避问题", **fields}, table.ctx)
    assert result.get("error")
    assert not table.requests


def test_chat_rejects_prose_then_keeps_first_failed_roll(table, monkeypatch):
    bad = {**CHECK, "adjustment": "屋内昏暗"}
    good = {**CHECK, "reason": "屋内昏暗", "difficulty": "hard", "adjustment": "+10", "penalty_dice": 1}
    retry = {"player_name": "tester", "skill": "侦察检定", "adjustment": "+20", "bonus_dice": 1}
    script = Script([(ROOM, bad)], [(ROOM, good)], [(ROOM, retry)])
    script.text = "窗外传来脚步声。请重新投一次侦查检定。"
    monkeypatch.setattr(turn_pipeline, "run_agent_completion", runtime.run_agent_completion)
    monkeypatch.setattr(turn_pipeline, "_post_ai_request", lambda *a, **kw: script)
    marks = []
    monkeypatch.setattr(dice, "_record_growth_mark", lambda *args: marks.append(args))
    source = say(table.a, "我查看窗台")
    assert ask(table.a, "我查看窗台", [source["id"]], publish_reply=True) == "窗外传来脚步声。"
    error, first, repeat = script.replies
    assert "reason" in error["error"]
    assert len(table.requests) == len(marks) == 1
    assert table.finished == [("", "", "")]
    assert table.requests[0]["check"]["target"] == 47
    assert table.requests[0]["check"]["reason"] == "屋内昏暗"
    assert table.requests[0]["check"]["adjustment"] == "+10"
    assert first["reason"] == "屋内昏暗"
    assert repeat["reused"] and repeat["faces"] == [5, 8, 4]
    assert first["rolls"] == repeat["rolls"] == [58, 48]
    assert first["roll"] == repeat["roll"] == 58
    assert first["target"] == repeat["target"] == 47
    assert first["success"] is repeat["success"] is False
    replay, status = table.replays[0]
    assert status == "already_rolled" and replay["roll"] == 58
    assert player_roll.result_snapshot(replay)["check_reason"] == "屋内昏暗"
    assert player_roll.result_snapshot(replay)["check_adjustment"] == "+10"


def test_aliases_and_alternate_check_tool_do_not_reroll(table):
    completion, replies = run(table.ctx, [(ROOM, CHECK), (RAW, {"skill": "侦察", "target": 99})],
                              [(ROOM, {**CHECK, "adjustment": "-10"})],
                              [(RAW, {"skill": "侦查判定", "target": 20, "character_name": "沈知还"})])
    assert len(completion.tool_messages) == len(table.requests) == 1
    assert len(replies) == 4 and all(r["roll"] == 58 for r in replies)
    assert all(r["duplicate_check"] and r["success"] for r in replies[1:])


def test_distinct_players_skills_and_next_turn_are_independent(table):
    result, replies = run(table.ctx, [(ROOM, CHECK), (ROOM, {**CHECK, "player_name": "沈知还"}),
                                      (ROOM, {**CHECK, "skill": "心理学"})])
    assert len(result.tool_messages) == len(replies) == 3
    assert [req["roller"]["user_id"] for req in table.requests] == ["1", "2", "1"]
    table.faces = [1, 2]
    _, replies = run(table.ctx, [(ROOM, CHECK)])
    assert len(table.requests) == 4 and replies[0]["roll"] == 12


def test_same_turn_provider_retry_keeps_roll_and_single_visible_message(table):
    table.ctx.tool_state["turn_checks"] = []
    run(table.ctx, [(ROOM, CHECK)])
    table.faces = [1, 2]
    result, replies = run(table.ctx, [(ROOM, CHECK)])
    assert len(table.requests) == len(result.tool_messages) == 1
    assert replies[0]["reused"] and replies[0]["roll"] == 58


def test_first_valid_submission_survives_bad_faces_and_concurrent_card_edit(table):
    rejected = []

    def before_submit(key):
        for bad_faces in ([3], [13, 2], [5, 2, 9]):
            rejected.append(player_roll.submit_faces(*key, bad_faces)[1])
        info = room_rules.load_room_info(table.directory)
        info["members"][0]["character_card"]["skills"][0]["value"] = 15
        room_rules.save_room_info(table.directory, info)

    table.on_begin = before_submit
    _, replies = run(table.ctx, [(ROOM, CHECK), (ROOM, CHECK)])
    assert rejected == ["invalid_faces"] * 3
    assert len(table.requests) == 1 and table.finished == [("", "", "")]
    assert all(r["faces"] == [5, 8] and r["target"] == 75 and r["success"] for r in replies)
    assert table.ctx.room_info()["members"][0]["character_card"]["skills"][0]["value"] == 15


def test_no_kp_reroll_via_bare_player_d100_but_damage_dice_still_work(table):
    bare = {"expression": "1D100", "player_roll": True}
    damage = {"expression": "1d6", "player_roll": True}
    _, replies = run(table.ctx, [(ROOM, CHECK)], [("dice.roll", bare), ("dice.roll", damage)])
    assert replies[1]["reused"] and replies[1]["roll"] == 58
    assert [r["plan"]["expression"] for r in table.requests] == ["1d100", "1d6"]


def test_invalid_dice_expression_does_not_open_a_fallback_d100(table):
    for expression in ("侦查", "101d100", "1d0"):
        result = dice.execute_roll_dice({"expression": expression, "player_roll": True}, table.ctx)
        assert result.get("error")
    assert not table.requests


def test_failed_clue_delivery_does_not_discard_a_valid_roll(table, monkeypatch):
    def broken(*args):
        raise OSError("unavailable")

    monkeypatch.setattr(dice, "reveal_trigger_after_check", broken)
    _, replies = run(table.ctx, [(ROOM, {**CHECK, "trigger_id": "1"})], [(ROOM, CHECK)])
    assert len(table.requests) == 1 and replies[0]["trigger_error"]
    assert replies[1]["reused"] and replies[1]["roll"] == 58


def test_manual_target_then_room_alias_keeps_original_bonus_dice(table):
    raw = {"skill": "侦察", "target": 60, "bonus_dice": 1, "reason": "视线清晰"}
    _, replies = run(table.ctx, [(RAW, raw)], [(ROOM, CHECK)])
    assert len(table.requests) == 1
    assert replies[1]["reused"] and replies[1]["faces"] == [5, 8, 4]
    assert all(r["roll"] == 48 and r["target"] == 60 for r in replies)


def test_reason_visible_in_history_but_does_not_change_the_threshold(table):
    result, replies = run(table.ctx, [(ROOM, {**CHECK, "reason": "距离目标还有 10 米"})])
    assert table.requests[0]["check"]["target"] == replies[0]["target"] == 75
    assert not replies[0]["adjustment"]
    message = result.tool_messages[0]
    assert message["metadata"]["dice_roll"]["check_reason"] == "距离目标还有 10 米"
    assert message["content"].count("判定理由：距离目标还有 10 米") == 1


@pytest.mark.parametrize("value", [None, "", "  ", 10, "+10", "侦查", "剧情需要", "。", "太长" * 61])
def test_kp_must_explain_before_requesting_either_type_of_check(table, value):
    for tool in (dice.ROLL_ROOM_CHECK_TOOL, dice.ROLL_COC_CHECK_TOOL):
        assert "reason" in tool.parameters["required"]
        args = {**CHECK, "target": 75, "reason": value}
        if value is None:
            args.pop("reason")
        result = tool.handler(args, table.ctx)
        assert "reason" in result["error"]
    assert not table.requests


def test_kp_corrects_missing_or_private_reason_before_single_request(table):
    table.ctx.tool_state["check_reason_allowed"] = lambda text: "密函" not in text
    _, replies = run(table.ctx, [(ROOM, {"skill": "侦查", "player_name": "韩川"})],
                     [(ROOM, {**CHECK, "reason": "密函中提到了窗台"})], [(ROOM, CHECK)])
    assert len(table.requests) == 1 and "reason" in replies[0]["error"]
    assert "未公开" in replies[1]["error"] and replies[2]["success"]
    assert table.requests[0]["check"]["reason"] == CHECK["reason"]


def test_text_only_result_includes_public_reason_once(table, monkeypatch):
    monkeypatch.setattr(dice, "_should_wait_for_visual_roll", lambda *a: False)
    monkeypatch.setattr(dice, "_should_wait_for_player", lambda *a: False)
    result = dice.execute_roll_coc_check({**CHECK, "target": 75, "adjustment": "-10"}, table.ctx)
    assert not table.requests
    message = result["visible_message"]
    assert message["content"].count(CHECK["reason"]) == 1
    assert "数值修正：-10" in message["content"]
    assert message["metadata"]["dice_roll"]["target"] == 65


@pytest.mark.parametrize("line", [
    "请重投。", "请再掷一次骰子。", "请重新进行一次「侦察」检定。", "请重新投一次侦查检定。",
])
def test_remove_explicit_reroll_demands_after_a_check_only(line):
    assert strip_reroll_requests("没能看清。" + line, [{"label": "侦察"}]) == "没能看清。"
    assert strip_reroll_requests(line, []) == line


@pytest.mark.parametrize("line", [
    "无需重投。", "他轻声说：“请再掷一次。”", "请再投一次伤害骰。", "请再投一次心理学检定。",
    "请再投一枚硬币。", "再来一次。", "请不要重新投骰。",
])
def test_preserve_unrelated_narration(line):
    assert strip_reroll_requests(line, [{"label": "侦察"}]) == line
