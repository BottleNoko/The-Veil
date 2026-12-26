"""Two authenticated investigators, public dialogue and stored turn checkpoints."""
import json
from types import SimpleNamespace
import pytest

from test_dialogue_turn import dialogue, MARTIN
from test_hint_guard import _reset_response_caches
from test_kp_reply_quotes import ask, room, save, say
from trpg_server import room_rules
from trpg_server.agents import kp_interactions as interactions, turn_pipeline
from trpg_server.agents.narrative.state_store import load_narrative_state, save_narrative_state

QUESTION = "我问马丁，邮局在哪里？"
AGAIN = "我向马丁打听，怎么去邮局？"
OLD = "邮局就在教堂对面的街角。"
MORE = "不过今天有人换了门锁。"
PREFIX = "【NPC:马丁】"


def respond(dialogue, text, reply, client=None):
    client = client or dialogue.a
    source = say(client, text)
    mid = f"ai-converse-{len(dialogue.calls)+1}"
    dialogue.reply = reply
    answer = ask(client, text, [source["id"]], mid)
    save(client, answer, mid)
    return answer


def instructions(dialogue):
    return "\n".join(m["content"] for m in dialogue.calls[-1] if m["role"] == "system")


def introduce(dialogue):
    dialogue.turn("我抬头看过去。", MARTIN)
    respond(dialogue, QUESTION, PREFIX + OLD)


@pytest.mark.parametrize("quote", [False, True])
def test_other_listener_rephrases_five_turns_later(dialogue, quote):
    introduce(dialogue)
    for i in range(4):
        respond(dialogue, "我翻一页。", f"第{i+1}页是空白的。")
    speech = "“" + OLD + MORE + "”" if quote else OLD + MORE
    result = respond(dialogue, AGAIN, PREFIX + speech, dialogue.b)
    assert "发问者当时在场" in instructions(dialogue)
    assert MORE in result and OLD not in result
    if quote:
        assert f"“{MORE}”" in result


@pytest.mark.parametrize("change", ["card", "place", "unconscious"])
def test_new_or_absent_investigator_can_hear_whole_response(dialogue, change):
    def move(place):
        state = load_narrative_state(dialogue.directory)
        state["party_locations"]["2"] = place
        save_narrative_state(dialogue.directory, state)
    if change == "place":
        move("room_cellar")
    elif change == "unconscious":
        info = room_rules.load_room_info(dialogue.directory)
        info["members"][1]["character_state"] = {"unconscious": True}
        room_rules.save_room_info(dialogue.directory, info)
    introduce(dialogue)
    if change == "card":
        info = room_rules.load_room_info(dialogue.directory)
        info["members"][1]["character_card"]["id"] = "c3"
        room_rules.save_room_info(dialogue.directory, info)
    elif change == "unconscious":
        info = room_rules.load_room_info(dialogue.directory)
        info["members"][1]["character_state"] = {"unconscious": False}
        room_rules.save_room_info(dialogue.directory, info)
    else:
        move("room_hall")
    result = respond(dialogue, AGAIN, PREFIX + OLD + MORE, dialogue.b)
    assert "发问者当时在场" not in instructions(dialogue)
    assert OLD in result and MORE in result


def test_follow_up_pronoun_uses_resolved_witness(dialogue):
    introduce(dialogue)
    reply = respond(dialogue, "我再问问他，邮局该怎么走？", PREFIX + OLD + MORE)
    assert MORE in reply and OLD not in reply


def test_different_witness_can_independently_confirm(dialogue):
    introduce(dialogue)
    dialogue.turn("我朝另一边抬头看过去。", MARTIN.replace("马丁", "彼得"))
    result = respond(dialogue, QUESTION.replace("马丁", "彼得"), "【NPC:彼得】" + OLD + MORE)
    assert "发问者当时在场" not in instructions(dialogue)
    assert OLD in result and MORE in result


def test_same_room_and_object_only_new_details(dialogue):
    old = "那只木箱的把手缠着旧布条。"
    new = "箱底渗出了一点水。"
    respond(dialogue, "我查看木箱。", old)
    reply = respond(dialogue, "我再观察一下木箱。", old + new, dialogue.b)
    assert new in reply and old not in reply


@pytest.mark.parametrize("question", ["请马丁详细再讲一次邮局在哪里？", "我出示证据，问马丁，邮局在哪里？"])
def test_recap_or_evidence_is_not_a_duplicate(dialogue, question):
    introduce(dialogue)
    result = respond(dialogue, question, PREFIX + OLD + MORE)
    assert OLD in result and "发问者当时在场" not in instructions(dialogue)


@pytest.mark.parametrize("action", ["我对马丁说，你再不说，我就砸店。", "我威胁马丁。"])
def test_pressure_is_specific_to_speaker(dialogue, action):
    dialogue.turn("我抬头看过去。", MARTIN)
    respond(dialogue, action, PREFIX + "别动手！")
    respond(dialogue, QUESTION, PREFIX + OLD)
    assert "曾施压" in instructions(dialogue)
    respond(dialogue, AGAIN, PREFIX + OLD, dialogue.b)
    assert "曾施压" not in instructions(dialogue)


def test_different_facts_and_reported_speech():
    assert interactions._event("我问马丁，谁威胁了你？") == ""
    assert interactions._event("我问马丁，店员曾经威胁过你吗？") == ""
    assert interactions._event("我没有威胁他。") == ""
    assert interactions._fingerprint(PREFIX, "温度为1.5度。") != interactions._fingerprint(PREFIX, "温度为15度。")
    assert interactions._facet("钟停在1.5吗？", "") != interactions._facet("钟停在15吗？", "")
    assert interactions._facet("号码是3-13吗？", "") != interactions._facet("号码是31-3吗？", "")
    assert interactions._fingerprint(PREFIX, OLD) != interactions._fingerprint("【NPC:小张】", OLD)
    assert "不凑段落" in interactions.pacing("我点头。")
    assert "反差" in interactions.pacing("我循着脚步声听。")


@pytest.mark.parametrize("reply", [
    "【NPC:马丁】\n" + OLD + MORE,
    PREFIX + "他接过烟。“" + OLD + MORE + "”他随即转过身。",
    PREFIX + "邮局不在教堂对面的街角。" + MORE,
])
def test_keep_separate_voice_tags_mixed_quotes_and_changed_testimony(dialogue, reply):
    introduce(dialogue)
    assert reply in respond(dialogue, AGAIN, reply)


def test_new_gesture_and_added_fact_survive_a_repeated_quote(dialogue):
    introduce(dialogue)
    response = respond(dialogue, AGAIN, PREFIX + "他接过烟。“" + OLD + MORE + "”")
    assert response == PREFIX + "他接过烟。“" + MORE + "”"


def test_elapsed_time_is_not_scenery(dialogue):
    for _ in range(2):
        result = respond(dialogue, "我看看大门。", "过了十分钟，门仍然紧闭。")
        assert "十分钟" in result
    assert load_narrative_state(dialogue.directory)["clock"]["story_minutes"] == 20


def test_all_old_details_can_be_confirmed_briefly(dialogue):
    long = PREFIX + OLD + "过了面包铺右转，门口有个蓝色的邮筒。别认错了，是蓝色的那个。"
    dialogue.turn("我抬头看过去。", MARTIN)
    respond(dialogue, QUESTION, long)
    answer = respond(dialogue, AGAIN, long, dialogue.b)
    assert answer and len(answer) < 25 and "蓝色" not in answer


def test_private_tool_http_response_and_public_voice(dialogue, monkeypatch):
    secret = "你注意到窗玻璃上有半个指印。"
    voices, deliveries = [], []
    monkeypatch.setattr("trpg_server.plugins.plugin_registry",
                        lambda: {"investigator-book": SimpleNamespace(loaded=True)})
    monkeypatch.setattr(turn_pipeline, "prepare_voice", lambda text, **kw: voices.append(text) or {})

    def complete(**kw):
        enabled = set(kw["profile"].tool_names) - set(kw["excluded_tools"] or [])
        assert {"investigator.private_intel", "narrative.plan_npc"}.issubset(enabled)
        tool = kw["registry"].get("investigator.private_intel")
        deliveries.append(tool.handler({"recipient": "沈知还", "observation": secret}, kw["context"]))
        return turn_pipeline.AgentCompletionResult(content=json.dumps({
            "narration": secret, "npc_actions": [{"name": "某人", "action": secret}],
            "options": [secret], "state_updates": {"clues": [secret]},
            "triggered_files": [{"trigger_id": "one", "reason": secret}],
        }, ensure_ascii=False), response_data={"direct_message": {"text": secret}})

    monkeypatch.setattr(turn_pipeline, "run_agent_completion", complete)
    text = "我观察窗户。"
    src = say(dialogue.a, text)
    result = dialogue.a.post("/api/chat", json={"room_id": "r-1", "content": text,
                             "source_ids": [src["id"]], "ai_request_id": "ai-private-demo"})
    assert result.status_code == 200, result.json
    assert deliveries[0].get("ok"), deliveries
    assert secret not in json.dumps(result.json, ensure_ascii=False)
    assert voices and secret not in "".join(voices)
    assert "指印" not in str(load_narrative_state(dialogue.directory))
