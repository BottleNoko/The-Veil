"""Public KP round trips, only model and audio are mocked."""
import pytest

from test_dialogue_turn import dialogue
from test_hint_guard import _reset_response_caches
from test_kp_reply_quotes import ask, room, save, say
from test_kp_roll_once import RAW, ROOM, Script, table
from test_npc_aliases import BEACH
from trpg_server import room_rules
from trpg_server.agents import kp_witness as book, runtime, turn_pipeline
from trpg_server.agents.tools import coc7, dice
from trpg_server.routes.chat_helpers import _compact_history_with_ai

BILL = "比尔·维林加"
REPORT = "告诉警察视频的事情，我是因为这个视频过来的"
REPLY = BILL + "听到“短片”两个字，手里的笔停了下来。他从柜台底下抽出一张印着表格的纸，把它摆正。“片子昨天已经报上去了。镜头里有座塔，有个人影。”"
DENY = BILL + "抬头说：“你们早上可没一个人提过录像。片子是谁拍的？”"
COVER = ("他把门板扛到旋梯前，横着架在缺了踏板的那一格上，两头各搭住一级，"
         "用脚往下踩了两下试稳，老木板响了一声，没动。他顺着螺旋梯往上走。")


def load(room):
    with room.a.application.app_context():
        return turn_pipeline._load_history(1, "r-1")


def latest(room):
    return next(row["dialogue_state"] for row in reversed(load(room)[1])
                if row.get("dialogue_state"))


def systems(dialogue, prefix="【本人交谈记录】"):
    return "\n".join(line for x in dialogue.calls[-1] if x["role"] == "system"
                     for line in x["content"].splitlines() if prefix in line)


def reviewed(dialogue, question, reply, rid):
    src = say(dialogue.a, question)
    dialogue.reply = reply
    answer = ask(dialogue.a, question, [src["id"]], rid)
    save(dialogue.a, answer, rid)
    return answer


def report(dialogue):
    dialogue.turn("等警察到了，推进剧情", BEACH)
    dialogue.turn(REPORT, REPLY)
    assert latest(dialogue)["witnesses"]["rows"][-1]["heard"] == REPORT


def compress(room, legacy=False):
    path, history = load(room)
    compact = _compact_history_with_ai(lambda _: {"choices": [{"message": {"content": "大家等到了傍晚。"}}]},
                                       "mock", history)
    if legacy:
        compact[-1]["dialogue_state"].pop("witnesses")
    turn_pipeline.write_json_atomic(path, compact)


@pytest.mark.parametrize("legacy", [False, True])
def test_both_sides_survive_rolling_compaction_and_old_save(dialogue, legacy):
    report(dialogue)
    compress(dialogue, legacy)
    out = reviewed(dialogue, "把之前的故事线告诉警察", DENY, "ai-reviewed-3")
    assert BILL in systems(dialogue)
    matched = next(x["content"].split("【本人交谈记录】")[1] for x in dialogue.calls[-1]
                   if "【本人交谈记录】" in x["content"])
    assert REPORT in matched and "镜头里有座塔" in matched
    assert "可没一个人提" not in out and "片子是谁拍的" in out
    assert "可没一个人提" not in str(latest(dialogue)["witnesses"])
    assert "可没一个人提" not in load(dialogue)[1][-1]["content"]


def test_follow_up_and_same_answer_does_not_ask_known_name_twice(dialogue):
    report(dialogue)
    reply = "比尔抬头说：“你没说画面里有座塔。那是什么时候拍的？”"
    out = reviewed(dialogue, "我说过", reply, "ai-review-followup")
    assert "没说画面" not in out and "什么时候" in out
    out = reviewed(dialogue, "跟警察说卢卡斯有问题",
                   "比尔问道：“费尔顿电脑店那个卢卡斯？”他抬眼：“他叫什么、在哪间店、你凭什么怀疑他？”",
                   "ai-review-lucas")
    assert "他叫什么" not in out and "凭什么怀疑" in out


@pytest.mark.parametrize("change", ["other", "card", "epoch", "actor"])
def test_does_not_put_words_in_someone_elses_mouth(dialogue, change):
    report(dialogue)
    if change in ("card", "epoch"):
        info = room_rules.load_room_info(dialogue.directory)
        if change == "card":
            info["members"][0]["character_card"]["id"] = "replacement"
        else:
            info["dialogue_epoch"] = "restart"
        room_rules.save_room_info(dialogue.directory, info)
    if change == "epoch":
        dialogue.turn("等警察到了", "比尔·维林加带着两名警员走来。")
    if change == "actor":
        dialogue.turn("看门口", "马丁抬起头。“你找我？”")
        dialogue.turn("跟马丁说录像的事情", "马丁抬头说：“我没听说过这段录像。”")
    else:
        dialogue.turn("跟比尔说录像的事情", DENY, client=dialogue.b if change == "other" else None)
    if change == "actor":
        section = next(x["content"].split("【本人交谈记录】")[1] for x in dialogue.calls[-1]
                       if "【本人交谈记录】" in x["content"])
        assert "马丁" in section and REPORT not in section and "有座塔" not in section
    else:
        assert not systems(dialogue)


def test_do_not_erase_new_questions_testimony_or_aside(dialogue):
    report(dialogue)
    for body in ["你没说是谁拍的视频。", "我没说过会把录像给你。", "你没提过另一段录像。", "你没说录像丢了。", "你没提过录像吗？"]:
        dialogue.turn("跟比尔说录像", "比尔点头。“" + body + "”")
    dialogue.turn("跟比尔说录像", "比尔点头。“我记得。”马丁抬头说：“你没提过录像。”")


def test_private_and_unconfirmed_actions_are_not_testimony():
    person = {"name": BILL}
    assert not book._entry(person, "x", "a", "我悄悄告诉比尔", REPLY)
    assert not book._entry(person, "x", "a", REPORT, "他没听见。“什么？”")
    assert not book._entry(person, "x", "a", REPORT, "【NPC：卢卡斯】“他没说过。”")
    assert not book._entry({"name": "警察"}, "x", "a", REPORT, "警察点头。“我听到了。”")


def test_real_turn_scene_guard_blocks_before_any_dice(dialogue, monkeypatch):
    dialogue.turn("把门拆下来当作踏板", COVER)
    actual = {}
    def complete(**kw):
        ctx = kw["context"]
        dialogue.calls.append(kw["base_payload"]["messages"])
        actual.update(dice.execute_roll_coc_check(
            {"skill": "攀爬", "target": 70, "reason": "跨过螺旋梯第四级缺失的踏板"}, ctx))
        return turn_pipeline.AgentCompletionResult(content="你踩着门板走到二楼。")
    monkeypatch.setattr(turn_pipeline, "run_agent_completion", complete)
    dialogue.turn("去二楼", "你踩着门板走到二楼。", client=dialogue.b)
    assert "无需再次检定" in actual["error"]
    assert "已用木板" in systems(dialogue, "【现场变更】")


def test_implicit_denial_requires_a_single_explicit_topic(dialogue):
    report(dialogue)
    bad = "比尔问道：“录像带在你手机里？今天早上在警局门口站着的时候，可没一个人提这个。”"
    out = reviewed(dialogue, "把事情告诉警察", bad, "ai-denial-specific")
    assert "可没一个人" not in out and "录像带在你手机" in out
    ok = "比尔问道：“钥匙和录像带在你手机里？之前可没一个人提这个。”"
    dialogue.turn("跟比尔说我有疑问", ok)


def test_voice_tags_do_not_mix_up_two_speakers(dialogue):
    report(dialogue)
    out = reviewed(dialogue, "对比尔说之前已经提过", "【NPC：比尔】你没说过录像。你有副本吗？", "ai-voice")
    assert "没说过录像" not in out and "副本" in out
    out = reviewed(dialogue, "跟比尔说已经提过", "【NPC：比尔】我记得。\n【NPC：马丁】你没说过录像。", "ai-voice2")
    assert "没说过录像" in out


def test_shop_clerk_not_stepping_out_of_shop_is_still_there(dialogue):
    scene = ("布帘从中间被整个拨开，老张没走出来，手还搭在布边上。"
             "比尔往前半步，挡住门框。“老张，我不进门。”老张没有立刻答话，"
             "柜台上那半杯茶的表面被机器的震动推出一圈细纹，他抬手把螺丝刀拨了拨。")
    dialogue.turn("老张你事发了，该老实交代了", scene)
    dialogue.turn("我们找到了失踪者的尸体", "老张抬头说：“我明白。”")
    dialogue.turn("跟老张说我们找到了失踪者的尸体", "老张把东西拿出来。")
    assert "本轮交谈对象「老张」" in systems(dialogue, "本轮交谈对象")


def test_a_report_of_silence_does_not_move_a_person(dialogue):
    dialogue.turn("检查店里", "店主摇头。“老张没有立刻答话，他抬手指了指门外。”")
    dialogue.turn("跟老张说我们找到了失踪者的尸体")


DOOR = ("杰伦听完这句话，眼睛眯了起来。“有人介绍你来的。”他把这句话在嘴里嚼了一遍，"
        "“那你倒是说个人名出来啊。谁让你来的？”门缝后那截走廊的电视声彻底停了。")
STILL_CLOSED = "杰伦摇头。“我认识他。门还是不能开。”"


def test_name_is_an_answer_to_the_previous_speaker_only(dialogue):
    dialogue.turn("有人介绍我来的", DOOR)
    compress(dialogue)
    dialogue.turn("卢卡斯", STILL_CLOSED)
    assert "本轮交谈对象「杰伦」" in systems(dialogue, "本轮交谈对象")
    assert "不追加社交检定" in systems(dialogue, "【补答姓名】")
    assert latest(dialogue)["witnesses"]["rows"][-1]["heard"] == "卢卡斯"
    dialogue.turn("卢卡斯", STILL_CLOSED)
    assert not systems(dialogue, "【补答姓名】")


@pytest.mark.parametrize("change", ["other", "card", "turn", "left"])
def test_name_answer_does_not_transfer_or_stay_pending(dialogue, change):
    dialogue.turn("有人介绍我来的", DOOR)
    if change == "card":
        info = room_rules.load_room_info(dialogue.directory)
        info["members"][0]["character_card"]["id"] = "new-card"
        room_rules.save_room_info(dialogue.directory, info)
    elif change == "turn":
        dialogue.turn("看看街道", "雨还没停。")
    elif change == "left":
        dialogue.turn("等等", "杰伦转身离开。")
    dialogue.turn("卢卡斯", "四周一片安静。", client=dialogue.b if change == "other" else dialogue.a)
    assert not systems(dialogue, "【补答姓名】")


@pytest.mark.parametrize("action", ["说服他", "骗他说卢卡斯", "威胁他", "卢卡斯，给我开门",
                                     "找卢卡斯", "对马丁说卢卡斯", "我不知道", "勒索他", "给钱", "我用话术"])
def test_name_prompt_cannot_bypass_a_new_action(action):
    assert not book._name_reply("谁让你来的？", action)


def test_actual_dice_tools_receive_the_name_guard_before_rolling(dialogue, table, monkeypatch):
    info = room_rules.load_room_info(table.directory)
    info["members"][0]["character_card"]["skills"].append({"name": "说服", "value": 70})
    room_rules.save_room_info(table.directory, info)
    dialogue.turn("有人介绍我来的", DOOR)
    args = {"player_name": "韩川", "skill": "说服", "reason": "门口的人不信任来者"}
    script = Script([(ROOM, args)], [(RAW, {"skill": "话术", "player_name": "沈知还", "target": 10,
                                            "reason": args["reason"]})])
    script.text = STILL_CLOSED
    monkeypatch.setattr(turn_pipeline, "run_agent_completion", runtime.run_agent_completion)
    monkeypatch.setattr(turn_pipeline, "_post_ai_request", lambda *a, **kw: script)
    prompt = "卢卡斯"
    source = say(table.a, prompt)
    assert STILL_CLOSED in ask(table.a, prompt, [source["id"]], "ai-name-only")
    assert len(script.replies) == 2 and all("补答姓名" in r["error"] for r in script.replies)
    assert not table.requests


def test_optional_social_tool_and_normal_checks_keep_actor_scope(dialogue, monkeypatch):
    info = room_rules.load_room_info(dialogue.directory)
    info.setdefault("house_rules", {})["coc7_social_difficulty"] = True
    room_rules.save_room_info(dialogue.directory, info)
    dialogue.turn("有人介绍我来的", DOOR)
    checked = {}

    def complete(**kw):
        ctx = kw["context"]
        dialogue.calls.append(kw["base_payload"]["messages"])
        guard = ctx.tool_state["scene_check_guard"]
        checked["same"] = coc7.execute_social_check({"player_name": "韩川", "name": "说服"}, ctx)
        checked["other"] = guard({"player_name": "沈知还", "name": "说服"})
        checked["different"] = guard({"player_name": "韩川", "skill": "聆听"})
        checked["gated"] = guard({"player_name": "韩川", "skill": "说服", "trigger_id": "a"})
        return turn_pipeline.AgentCompletionResult(content=STILL_CLOSED)

    monkeypatch.setattr(turn_pipeline, "run_agent_completion", complete)
    dialogue.turn("卢卡斯", STILL_CLOSED)
    assert "补答姓名" in checked["same"]["error"]
    assert not any(checked[k] for k in ("other", "different", "gated"))
