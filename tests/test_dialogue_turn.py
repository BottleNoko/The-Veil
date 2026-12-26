"""公开聊天连续回合中的临时交谈对象。仅替换模型和语音，不替换人物或位置判断。"""
import re

import pytest

from test_hint_guard import _reset_response_caches
from test_kp_reply_quotes import ask, room, say
from test_scene_presence import bundle
from trpg_server import room_rules
from trpg_server.agents import turn_pipeline
from trpg_server.agents.narrative.state_store import load_narrative_state, save_narrative_state
from trpg_server.agents.narrative.store import save_bundle


MARTIN = "马丁把皮套带子从手上松开，另一只手已经摸进大衣口袋，抽出一本翻得起毛的小本子。“找朋友。”"
ANSWER_MARTIN = "好的，如果有需要，我们会叫你的，对马丁说道"
WOMAN = "女人抬头看向你，低声说：“还有事吗？”"


def public_turn(room, client, source, request_id):
    """Use the browser's public turn path, then simulate the two readers finishing."""
    from test_multiplayer_pace import mark, status
    answer = ask(client, source["content"], [source["id"]], request_id, publish_reply=True)
    for reader in (room.a, room.b):
        phase = status(reader)
        if phase["active"]:
            mark(reader, phase["id"], "ready")
    return answer


@pytest.fixture
def dialogue(room, tmp_path, monkeypatch):
    info = room_rules.load_room_info(room.directory)
    info.update(room_mode="scripted", scenario_binding="required", scenario_id="s1")
    room_rules.save_room_info(room.directory, info)
    scene = tmp_path / "scenarios/s1"
    scene.mkdir(parents=True, exist_ok=True)
    (scene / "scenario.json").write_text('{"id":"s1","modules":[]}', encoding="utf-8")
    save_bundle(scene, bundle())
    save_narrative_state(room.directory, {
        "location": "room_hall", "clock": {"turn": 3},
        "party_locations": {"1": "room_hall", "2": "room_hall"},
    })
    sequence = 0
    voices = []

    def complete(**kwargs):
        room.calls.append(kwargs["base_payload"]["messages"])
        return turn_pipeline.AgentCompletionResult(content=room.reply, token_count=12,
                                                   prompt_token_count=10, completion_token_count=2)

    monkeypatch.setattr(turn_pipeline, "run_agent_completion", complete)
    monkeypatch.setattr(turn_pipeline, "prepare_voice", lambda text, **kw: voices.append(text) or {})

    def turn(text, reply=None, *, client=None):
        """持久化两边的聊天消息。没有预设回复时应由本地澄清拦截，模型不得收到请求。"""
        nonlocal sequence
        sequence += 1
        client = client or room.a
        source = say(client, text)
        request_id = f"ai-dialogue-{sequence}"
        room.reply = reply or "不该由模型回答。"
        before = len(room.calls)
        answer = public_turn(room, client, source, request_id)
        if reply is None:
            assert len(room.calls) == before, text
            assert answer and voices[-1] == answer
        else:
            assert len(room.calls) == before + 1, answer
            assert reply in answer
        return answer

    room.turn = turn
    return room


def _assert_addressee(dialogue, name):
    # 历史台词和当前玩家输入中也会有目标姓名，必须单独检查给模型的本轮指引。
    assert any(
        msg["role"] == "system" and re.search(r"本轮交谈对象[^。\n]{0,40}" + re.escape(name), msg["content"])
        for msg in dialogue.calls[-1]
    ), f"缺少指向{name}的本轮交谈对象提示"


def test_answer_new_speaker_identified_by_action(dialogue):
    dialogue.turn("我抬头看过去。", MARTIN)
    dialogue.turn(ANSWER_MARTIN, "他合起小本子，轻轻点头。")
    _assert_addressee(dialogue, "马丁")


@pytest.mark.parametrize("text", ["低声跟她说，我们朋友今天也被失踪了", "低声跟女人说，我们的朋友也失踪了"])
def test_answer_the_only_woman_in_the_scene(dialogue, text):
    dialogue.turn("我在柜台前停下。", WOMAN)
    dialogue.turn(text, "她握着杯子的手停住了。")
    _assert_addressee(dialogue, "女人")


@pytest.mark.parametrize(("player", "kp"), [
    ("我查看桌上的纸条。", "纸条上只写着一个名字，马丁。"),
    ("我看看周围。", "店员叹了口气：“听说马丁也在找朋友。”"),
    ("马丁站在我面前，开口说：“找朋友。”", "走廊里只有你的脚步声。"),
])
def test_a_mention_or_a_player_claim_does_not_create_a_speaker(dialogue, player, kp):
    dialogue.turn(player, kp)
    dialogue.turn(ANSWER_MARTIN)


def test_departure_ends_the_conversation(dialogue):
    dialogue.turn("我看看门口。", MARTIN)
    dialogue.turn("我等了一会儿。", "马丁转身离开了门厅，身影消失在街角。")
    dialogue.turn(ANSWER_MARTIN)


def test_speaker_does_not_follow_a_player_into_another_room(dialogue):
    dialogue.turn("我站在门边。", MARTIN)
    dialogue.turn("去地下室", "脚下的石阶有些潮湿。")
    state = load_narrative_state(dialogue.directory)
    assert state["party_locations"] == {"1": "room_cellar", "2": "room_hall"}
    dialogue.turn(ANSWER_MARTIN)


def test_other_player_cannot_talk_to_someone_across_a_split(dialogue):
    dialogue.turn("去地下室", "石阶下面传来滴水声。", client=dialogue.b)
    dialogue.turn("我看向门口。", MARTIN)
    state = load_narrative_state(dialogue.directory)
    assert state["party_locations"] == {"1": "room_hall", "2": "room_cellar"}
    dialogue.turn(ANSWER_MARTIN, client=dialogue.b)


@pytest.mark.parametrize(("npc", "name", "entry"), [
    ("zhang", "老张", {"location": "room_cellar"}),
    ("clerk", "店员", {"location": "room_hall", "status": "离场"}),
])
def test_explicit_npc_state_overrides_a_player_claim(dialogue, npc, name, entry):
    state = load_narrative_state(dialogue.directory)
    state["npc_state"] = {npc: entry}
    save_narrative_state(dialogue.directory, state)
    dialogue.turn(f"{name}站在我面前，我看了看周围。", "窗外有些雨声。")
    dialogue.turn(f"对{name}说，你好。")
    assert load_narrative_state(dialogue.directory)["npc_state"][npc] == entry


def _set_zhang(dialogue, **entry):
    state = load_narrative_state(dialogue.directory)
    state["npc_state"]["zhang"] = dict(entry)
    save_narrative_state(dialogue.directory, state)


ZHANG_HERE = "老张站在你面前，抬头看向你，低声说：“还有事吗？”"


def test_local_dialogue_can_outweigh_an_old_location_without_moving_the_npc(dialogue):
    old = {"visible": True, "location": "room_cellar"}
    _set_zhang(dialogue, **old)
    dialogue.turn("我抬起头。", ZHANG_HERE)
    assert load_narrative_state(dialogue.directory)["npc_state"]["zhang"] == old
    # 模型也要能明确写出此人的回复，不能在输出复核时又被旧位置挡住。
    dialogue.turn("对老张说，谢谢你的提醒。", "老张回答道：“不客气。”")
    _assert_addressee(dialogue, "老张")
    assert load_narrative_state(dialogue.directory)["npc_state"]["zhang"] == old


@pytest.mark.parametrize("change", ["moved", "left", "invisible", "narrated_exit"])
def test_new_evidence_ends_a_known_npc_conversation(dialogue, change):
    origin = "room_hall" if change == "moved" else "room_cellar"
    _set_zhang(dialogue, visible=True, location=origin)
    dialogue.turn("我抬起头。", ZHANG_HERE)
    if change == "narrated_exit":
        dialogue.turn("我退后一步。", "老张转身离开了门厅，走远了。")
    elif change == "left":
        _set_zhang(dialogue, visible=True, location=origin, status="离场")
    else:
        _set_zhang(dialogue, visible=change != "invisible", location="room_cellar")
    before = load_narrative_state(dialogue.directory)["npc_state"]["zhang"]
    dialogue.turn("对老张说，请稍等。")
    assert load_narrative_state(dialogue.directory)["npc_state"]["zhang"] == before


@pytest.mark.parametrize("narration", [
    "电话里，马丁低声说：“找朋友。”",
    "你回忆起昨天的情景，马丁站在你面前，低声说：“找朋友。”",
    "店员说：“马丁抬头看向我，低声说：‘找朋友。’”",
], ids=["telephone", "memory", "quoted_speech"])
def test_speech_outside_the_current_scene_does_not_establish_presence(dialogue, narration):
    dialogue.turn("我停下来听了一会儿。", narration)
    dialogue.turn(ANSWER_MARTIN)


def test_two_women_require_clarification_before_resolving_her(dialogue):
    dialogue.turn("我在门口停下。", "女人抬头看向你，低声说：“还有事吗？”女孩也抬头看向你，开口说：“请进。”")
    clarification = dialogue.turn("低声跟她说，我们的朋友也失踪了。")
    assert any(word in clarification for word in ("哪", "谁", "指明", "说清"))


def test_another_player_in_the_same_room_can_continue_the_conversation(dialogue):
    dialogue.turn("我看看门口。", MARTIN)
    dialogue.turn(ANSWER_MARTIN, "马丁合上了手里的小本子。", client=dialogue.b)
    _assert_addressee(dialogue, "马丁")


@pytest.mark.parametrize("phrase", ["我对着她轻声说，等一下。", "对那个女人说，等一下。", "跟那位女士说，等一下。"])
def test_woman_remains_addressable_when_a_man_takes_the_last_turn(dialogue, phrase):
    dialogue.turn("我停下来听。", "佩斯利没有立刻接话，目光落在你的脸上。她低声说：“还有事？”")
    dialogue.turn("我等另一位说完。", "马丁把本子从腋下抽出来。‘今天上午？’他看向你。")
    dialogue.turn(phrase, "她停住脚步。")
    _assert_addressee(dialogue, "佩斯利")


def test_no_gender_guess_from_the_last_of_two_unknowns(dialogue):
    dialogue.turn("我先看看门口。", "佩斯利抬头看向你。")
    dialogue.turn("我转过头。", MARTIN)
    assert "哪一位" in dialogue.turn("低声跟她说，失踪的还有我们的朋友。")


def test_address_one_of_a_pair_with_a_postposed_name(dialogue):
    dialogue.turn("我看看门边。", "佩斯利和马丁站在门边。")
    dialogue.turn(ANSWER_MARTIN, "马丁轻轻点头。")
    _assert_addressee(dialogue, "马丁")


@pytest.mark.parametrize("line", [
    "马丁摇头，转身离开了门厅。", "他走远了。", "马丁说道：“再见。”说完，转身离开。",
])
def test_later_departure_closes_an_existing_contact(dialogue, line):
    dialogue.turn("我看看门口。", MARTIN)
    dialogue.turn("我等他走。", line)
    dialogue.turn(ANSWER_MARTIN)


def test_voice_tag_of_a_caller_is_not_a_local_speaker(dialogue):
    dialogue.turn("我接起来。", "电话那头传来声音。\n【NPC:马丁】你找谁？")
    dialogue.turn(ANSWER_MARTIN)


def test_contact_survives_intervening_turns_but_not_a_message_restore(dialogue):
    import json
    folder = dialogue.directory / "nodes"
    folder.mkdir(exist_ok=True)
    (folder / "before.json").write_text(json.dumps({"messages": []}))
    dialogue.turn("我环顾四周。", MARTIN)
    for step in range(3):
        dialogue.turn(f"我留意窗外第{step + 1}辆车。", f"第{step + 1}辆车缓缓驶过。")
    dialogue.turn(ANSWER_MARTIN, "马丁点头。")
    _assert_addressee(dialogue, "马丁")
    response = dialogue.a.post("/api/rooms/r-1/nodes/before.json/restore")
    assert response.status_code == 200
    dialogue.turn(ANSWER_MARTIN)


def test_known_shopkeeper_can_answer_with_just_a_pronoun(dialogue):
    dialogue.turn("对店员说，您好。", "她抬起头，笑着点了点头。")
    _assert_addressee(dialogue, "店员")
    dialogue.turn("我向她低声询问，刚才有人来过吗？", "店员回答道：“有一位。”")
    _assert_addressee(dialogue, "店员")


def test_long_but_valid_response_remembers_the_last_actor(dialogue):
    cars = "".join(f"停在街边的第{i}辆旧车，车顶上积了厚厚的雪。" for i in range(1, 36))
    dialogue.turn("我在广场等待。", cars + MARTIN)
    dialogue.turn(ANSWER_MARTIN, "他点点头。")
    _assert_addressee(dialogue, "马丁")
