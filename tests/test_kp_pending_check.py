"""The KP may need to clarify who spoke, but a public social check is final."""
import json
from types import SimpleNamespace

import pytest

from test_dialogue_turn import MARTIN, dialogue
from test_hint_guard import _reset_response_caches
from test_kp_reply_quotes import ask, room, say
from test_kp_roll_once import RAW, ROOM, Script, run, table
from test_multiplayer_pace import mark, status
from trpg_server import room_rules
from trpg_server.agents import runtime, turn_pipeline
from trpg_server.agents.kp_pending_check import PendingCheck


ASK = "跟警察说卢卡斯有问题"
BLOCKED = "还不能确认对方在场，请先确认交谈对象。"
CHECK = {"player_name": "韩川", "skill": "说服", "reason": "争取对方协助调查"}


@pytest.mark.parametrize("skill,second_question,reuse", [
    ("说服", "向马丁打听老张", True),
    ("取悦", "向马丁打听老张", True),
    ("说服", "我先递上二十元，向马丁打听老张", False),
    ("说服", "我拿枪威吓他，向马丁打听老张", False),
])
def test_http_guard_recovery_only_for_same_action(dialogue, table, monkeypatch, skill, second_question, reuse):
    info = room_rules.load_room_info(table.directory)
    info["members"][0]["character_card"]["skills"].append({"name": skill, "value": 70})
    room_rules.save_room_info(table.directory, info)
    dialogue.turn("我抬头看过去。", MARTIN)
    monkeypatch.setattr(turn_pipeline, "run_agent_completion", runtime.run_agent_completion)
    table.faces = [3, 7]

    def speak(n, question, answer):
        script = Script([(ROOM, {**CHECK, "skill": skill})])
        script.text = answer
        monkeypatch.setattr(turn_pipeline, "_post_ai_request", lambda *a, **kw: script)
        source = say(table.a, question)
        text = ask(table.a, question, [source["id"]], f"blocked-{n}", publish_reply=True)
        return text, script.replies

    blocked_text, initial = speak(1, "向马丁打听老张", "老张回答道：谁找我？")
    assert f"{skill}检定成功" in blocked_text and "谁找我" not in blocked_text
    assert initial[0]["roll"] == 37
    reading = status(table.a)["id"]
    mark(table.a, reading, "ready")
    mark(table.b, reading, "ready")
    table.faces = [9, 1]
    text, second = speak(2, second_question, "马丁点头，合上记事本。")
    assert "马丁点头" in text and second[0].get("reused", False) is reuse
    assert second[0]["roll"] == (37 if reuse else 91)
    assert len(table.requests) == (1 if reuse else 2)
    messages = json.loads((table.directory / "messages.json").read_text(encoding="utf-8"))
    assert len([msg for msg in messages if msg["type"] == "dice"]) == len(table.requests)


def interaction(request=ASK, **changes):
    dialogue = SimpleNamespace(
        user_id=1, place="beach", scenario="s1", epoch="branch",
        runtime=SimpleNamespace(room_info={"scenario_version": "1"}),
        _nearby=lambda p: not p.get("gone"), _valid=lambda p: not p.get("dead"),
    )
    turn = SimpleNamespace(dialogue=dialogue, actor="bound-card", npc="bill", scene="beach-rocks",
                           person={"name": "比尔"}, place="beach", request=request, topic="", joint=False, recap=False)
    return SimpleNamespace(**{**vars(turn), **changes})


def history(saved):
    state = dict(scenario="s1", epoch="branch", pending_check=saved)
    return [{"role": "system", "compact": True, "dialogue_state": json.loads(json.dumps(state))}]


@pytest.mark.parametrize("faces,success", [([3, 7], True), ([8, 2], False)])
@pytest.mark.parametrize("tool", [RAW, ROOM])
def test_real_runtime_reuses_public_roll_without_second_card_or_growth(table, faces, success, tool, monkeypatch):
    info = room_rules.load_room_info(table.directory)
    info["members"][0]["character_card"]["skills"].append({"name": "说服", "value": 70})
    room_rules.save_room_info(table.directory, info)
    marks = []
    monkeypatch.setattr("trpg_server.agents.tools.dice._record_growth_mark", lambda *args: marks.append(1))
    table.faces = faces
    tools = table.ctx.tool_state
    first = PendingCheck(interaction(), [], tools)
    result, replies = run(table.ctx, [(tool, {**CHECK, "target": 70})])
    assert replies[0]["success"] is success and len(result.tool_messages) == 1
    text = first.finish({"npc_conflict"}, BLOCKED)
    assert ("说服检定成功" if success else "说服检定失败") in text
    assert "无需重投" in text
    saved = first.checkpoint()
    assert saved and "message" not in saved
    tools.pop("rolled_checks")
    tools["turn_checks"] = []
    second = PendingCheck(interaction("跟比尔说卢卡斯有问题"), history(saved), tools)
    assert second.resumed
    table.faces = [1, 1]
    result, retries = run(table.ctx, [(ROOM, {**CHECK, "adjustment": "+20"})],
                          [(RAW, {**CHECK, "target": 95})], [("dice.roll", {"expression": "1d100", "player_roll": True})])
    assert not result.tool_messages and len(table.requests) == 1 and len(marks) == (1 if tool == ROOM else 0)
    assert len(retries) == 3 and all(row["reused"] and row["duplicate_check"] for row in retries)
    assert all(row["roll"] == replies[0]["roll"] and row["faces"] == faces and row["success"] is success
               for row in retries)
    assert second.finish(set(), "比尔合上本子。") == "比尔合上本子。"
    assert second.checkpoint() is None


def roll():
    return dict(
        label="说服", roller="uid:1", tool=ROOM, summary="禁止透传的摘要",
        outcome=dict(roll=37, target=70, success=True, reason="禁止透传的原文", secret_key="禁止透传的额外字段"),
        message={"type": "dice", "metadata": {
            "check_type": "room", "tool_name": ROOM,
            "dice_roll": {"mode": "percentile", "roll": 37, "success": True, "check_name": "说服"},
        }},
    )


def blocked(turn=None):
    p = PendingCheck(turn or interaction(), [], {"rolled_checks": [roll()]})
    p.finish({"npc_conflict"}, BLOCKED)
    return p.checkpoint()


def test_no_free_text_or_other_tools_leak_from_checkpoint_or_saved_roll():
    saved = blocked()
    assert ASK not in json.dumps(saved, ensure_ascii=False)
    assert "禁止透传" not in json.dumps(saved, ensure_ascii=False)
    saved["outcome"].update(reason="禁止透传", faces=["禁止透传"], action_outcome={"secret": "禁止透传"})
    tools = {}
    p = PendingCheck(interaction(), history(saved), tools)
    assert p.resumed and "禁止透传" not in json.dumps(tools, ensure_ascii=False)
    assert "已保留" in p.finish({"npc_conflict"}, BLOCKED)
    assert p.checkpoint()["outcome"]["roll"] == 37


@pytest.mark.parametrize("turn", [
    None, interaction(actor="new-card"), interaction(npc="other"), interaction(scene="beach-stairs"),
    interaction(person={"gone": True}), interaction(person={"dead": True}),
    interaction(joint=True), interaction(recap=True), interaction("跟比尔说另一个人有问题"),
    interaction("跟比尔说卢卡斯没有问题"), interaction("跟比尔说卢卡斯有问题，出示证据"),
])
def test_scope_and_action_must_both_match(turn):
    tools = {}
    assert not PendingCheck(turn, history(blocked()), tools).resumed
    assert not tools


def test_branch_and_latest_checkpoint_only():
    prior = history(blocked())
    prior[0]["dialogue_state"]["epoch"] = "restored"
    assert not PendingCheck(interaction(), prior, {}).resumed
    later = history(blocked()) + [{"role": "assistant", "content": "比尔带人离开。"}]
    assert not PendingCheck(interaction(), later, {}).resumed
    other = interaction()
    other.dialogue.user_id = 2
    assert not PendingCheck(other, history(blocked()), {}).resumed
    assert not PendingCheck(interaction(), history(blocked()), {"kp_moved": True}).resumed


def test_no_pending_result_from_an_unblocked_answer_or_private_action():
    checks = {"rolled_checks": [roll()]}
    first = PendingCheck(interaction(), [], checks)
    assert first.finish(set(), "比尔点头。") == "比尔点头。"
    assert first.checkpoint() is None
    assert not blocked(interaction("暗投说服，再跟警察说卢卡斯有问题"))
    assert not blocked(interaction("我在他耳边偷偷解释"))


@pytest.mark.parametrize("case", ["no_card", "wrong_user", "private_used", "dark", "hidden", "private",
                                  "cancelled", "multiple", "other", "wrong_skill", "wrong_message", "missing"])
def test_cannot_promote_ambiguous_hidden_or_invalid_result(case):
    row = roll()
    tools = {"rolled_checks": [row]}
    if case == "no_card":
        row["message"] = None
    elif case == "wrong_user":
        row["roller"] = "uid:2"
    elif case == "private_used":
        tools["private_used"] = True
    elif case == "dark":
        row["message"]["metadata"]["dice_roll"]["dark"] = True
    elif case == "hidden":
        row["message"]["metadata"]["revealed_to"] = ["1"]
    elif case == "private":
        row["message"]["private"] = True
    elif case == "cancelled":
        row["outcome"]["cancelled"] = True
    elif case == "multiple":
        tools["rolled_checks"].append(roll())
    elif case == "other":
        row["tool"] = "other"
    elif case == "wrong_skill":
        row["label"] = "侦察"
    elif case == "wrong_message":
        row["message"]["metadata"]["dice_roll"]["success"] = False
    elif case == "missing":
        row["outcome"].pop("roll")
    pending = PendingCheck(interaction(), [], tools)
    assert pending.finish({"npc_conflict"}, BLOCKED) == BLOCKED
    assert pending.checkpoint() is None
