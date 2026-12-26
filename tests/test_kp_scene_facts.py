"""Shared scene facts are local evidence, never an automatic movement or an item grant."""
import json

import pytest

from test_dialogue_turn import dialogue
from test_kp_reply_quotes import ask, room, say
from test_kp_roll_once import RAW, ROOM, Script, table
from test_narrative_tools import _context
from trpg_server.agents import case_record, kp_agency
from trpg_server.agents.kp_dialogue import Dialogue
from trpg_server.agents.kp_scene_facts import SceneFacts, legacy_turns
from trpg_server.agents.narrative.runtime import NarrativeRuntime
from trpg_server.routes.chat_helpers import _compact_history_with_ai


PATCH = ("他把门板扛到旋梯前，横着架在缺了踏板的那一格上，两头各搭住一级，"
         "用脚往下踩了两下试稳，老木板响了一声，没动。他顺着螺旋梯往上走。")


@pytest.fixture
def rt(tmp_path):
    runtime = NarrativeRuntime.load(_context(tmp_path))
    runtime.room_info.update(id="room-1", members=[
        {"user_id": uid, "username": f"player{uid}", "character_card": {"name": f"玩家{uid}"}}
        for uid in (1, 2)])
    return runtime


def scene(rt, uid=1, history=(), request="我过去", detail="", messages=None):
    dialogue = Dialogue(rt, uid, history)
    dialogue.bind_scene({"scene_actor": str(uid), "scene_detail": detail})
    return SceneFacts(dialogue, history, room_dir=rt.room_dir, content=request, messages=messages)


def record(facts, line):
    facts.dialogue.observe(facts.content, line)
    facts.observe(line)
    checkpoint = dict(facts.dialogue.checkpoint(), scene_facts=facts.checkpoint())
    return [{"role": "user", "speaker": {"user_id": facts.dialogue.user_id}, "content": facts.content},
            {"role": "assistant", "content": line, "dialogue_state": checkpoint}]


def test_room_shares_step_after_compaction_and_return(rt):
    initial = record(scene(rt, request="把门拆下来当作踏板"), PATCH)

    def summarize(payload):
        assert "scene_facts" not in json.dumps(payload)
        return {"choices": [{"message": {"content": "他们走了上去。"}}]}

    saved = _compact_history_with_ai(summarize, "mock", initial)
    second = scene(rt, 2, saved, "去二楼")
    assert "楼梯缺口已用木板补作踏板" in second.directive()
    assert second.check_guard({"skill": "攀爬", "reason": "跨过螺旋梯第四级缺失的踏板"})
    assert second.check_guard({"skill": "敏捷", "reason": "通过楼梯缺口"})
    assert second.check_guard({"skill": "力量", "reason": "重新铺设木板"})
    rt.narrative["location"] = "room_cellar"
    assert not second.directive()
    away = record(second, "见不到人影了。")
    rt.narrative["location"] = "room_hall"
    assert "木板" in scene(rt, 1, away).directive()
    assert not rt.narrative.get("visited_objects")
    assert not rt.narrative.get("revealed_clues")


@pytest.mark.parametrize("prose", [
    "你把门板架在旋梯缺口上，踩了两下确认没有松动。",
    "你拆下门板，把它架在旋梯缺失的那一级踏板上，用力踩了几下，没有晃动。",
])
def test_stability_confirmation_does_not_negate_step_repair(rt, prose):
    history = record(scene(rt), prose)
    second = scene(rt, 2, history, "我走上二楼")
    assert "已用木板补作踏板" in second.directive()
    assert second.check_guard({"skill": "攀爬", "reason": "通过旋梯缺口"})
    assert not second.check_guard({"skill": "攀爬", "reason": "背着伤员通过旋梯缺口"})


@pytest.mark.parametrize("prose", [
    "你没有把门板架在旋梯缺口上，旁边的栏杆没有松动。",
    "如果把门板架在旋梯缺口上，踩了两下确认没有松动，就能通过。",
    "你想知道架在旋梯缺口上的门板有没有松动。",
    "你把门板架在旋梯缺口上，起初没有晃动，随后木板松动滑落。",
])
def test_unconfirmed_or_failed_step_still_requires_judgement(rt, prose):
    second = scene(rt, 2, record(scene(rt), prose))
    assert not second.check_guard({"skill": "攀爬", "reason": "通过旋梯缺口"})


@pytest.mark.parametrize("status", [
    "“绳子已经绑好了。”", "【NPC：门卫】梯子搭好了，木板也铺好了。", "一张照片上，梯子已经搭好了。",
    "如果木板架好了，就能过去。", "他们准备铺好木板。", "你没能把木板铺好。", "你试图架好梯子。",
    "通过判定以后就能把梯子架好。", "你把梯子架好了吗？", "你想起昨天梯子已经搭好了。",
    "你可以把木板铺在沟上。", "你要先搭好梯子。", "门卫说木板已铺好。", "你没搭好梯子。",
    "木板只铺了一半。", "梯子尚未搭好。", "你打算架好梯子。", "如果门打开了，绳索便会掉落。",
])
def test_player_claim_and_unconfirmed_work_grant_nothing(rt, status):
    facts = scene(rt, request="我搭好了梯子，也打开了门。")
    facts.observe(status)
    assert not facts.directive()


def test_split_and_detail_never_leak_known_work(rt):
    rt.narrative.update(party_split=True, party_locations={"1": "room_hall", "2": "room_cellar"})
    history = record(scene(rt, detail="前台"), "木梯已架稳，木板也搭好了。")
    assert not scene(rt, 2, history, detail="前台").directive()
    rt.narrative["party_locations"]["2"] = "room_hall"
    assert not scene(rt, 2, history, detail="厨房").directive()
    same = scene(rt, 2, history, detail="前台")
    assert "梯子已架好" in same.directive() and "木板已铺好" in same.directive()
    assert same.check_guard({"reason": "再次搭梯子"})
    rt.room_info["dialogue_epoch"] = "rewind"
    assert not scene(rt, 2, history, detail="前台").directive()
    rt.room_info.pop("dialogue_epoch")
    rt.room_info["id"] = "room-2"
    assert not scene(rt, 2, history, detail="前台").directive()


@pytest.mark.parametrize("setup,reason,invalid", [
    ("你把木板架在梯子上。", "重新铺木板", "木板被潮水冲走了。"),
    ("你拆下门板，把它架在旋梯缺失的那一级踏板上。", "跨过楼梯缺口", "木板没了。"),
    ("梯子已经搭好，你们可以直接通过。", "重新搭梯子", "梯子被踢翻了。"),
    ("梯子已经架稳。", "重新架梯子", "梯子被人收走了。"),
    ("你架起了一座木桥。", "重新搭建木桥", "木桥突然倒塌了。"),
    ("麻绳已经系牢。", "把绳索固定在墙上", "麻绳断了。"),
    ("你清除了路障。", "移开路障", "路障重新堵住了道路。"),
    ("你打开了前门。", "撬开前门", "前门重新锁上了。"),
    ("门锁被撬开了。", "撬门锁", "门又上锁了。"),
    (PATCH, "需要通过螺旋梯缺口", "踏板被人拆掉了。"),
])
def test_confirmed_work_reused_until_removed(rt, setup, reason, invalid):
    history = record(scene(rt), setup)
    facts = scene(rt, 2, history)
    assert facts.check_guard({"reason": reason})
    assert not facts.check_guard({"reason": reason, "trigger_id": 2})
    assert not facts.check_guard({"reason": "打开后门"})
    assert not scene(rt, 2, record(facts, invalid)).check_guard({"reason": reason})


@pytest.mark.parametrize("reason", [
    "木板湿滑，爬上去", "把木板搭到另一处缺口上", "沿着梯子躲避攻击", "重新搭一块断裂的木板",
    "检查梯子上是否有机关", "在木板上保持平衡以免失足", "爬上梯子后搜索夹层", "打开另一扇门",
    "一边背着队友一边沿梯子爬上去", "使用木板搭建第二座桥", "夜间悄悄通过木板", "观察门板上的字迹",
])
def test_new_risks_allowed_even_with_active_preparation(rt, reason):
    history = record(scene(rt), "梯子已架好，木板也铺好了。")
    facts = scene(rt, 2, history, "我上去")
    assert not facts.check_guard({"reason": reason})
    danger = scene(rt, 2, history, "我背着受伤的队友沿梯子爬上去")
    assert not danger.check_guard({"reason": "沿梯子爬上去"})


def test_review_only_reverses_clear_repeat_requests(rt):
    facts = scene(rt)
    facts.observe("梯子已经架稳，木板也铺好了。")
    assert facts.review("风停了。请重新架梯子并投一次力量检定。") == "风停了。梯子已架好，无需再次检定。"
    for text in ["“请重新架梯子并投一次力量检定。”", "请重新架梯子并投一次力量检定，以免滑倒。",
                 "无需重搭梯子。", "请进行敏捷检定。", "梯子架好了，外面还有人在喊。"]:
        assert facts.review(text) == text


def test_read_old_public_transcript_by_server_turn_not_proximity(rt, monkeypatch):
    old = [{"role": "system", "compact": True, "content": "有人在门厅。"}]
    messages = [
        {"id": "p", "sender_id": 1, "type": "player", "content": "把门拆下来当作踏板",
         "metadata": {"chat_target": "kp"}},
        {"id": "other", "sender_id": 2, "type": "player", "content": "我要搭梯子", "metadata": {"chat_target": "kp"}},
        {"type": "kp", "content": "梯子架好了。", "metadata": {"aiRequestId": "invent", "reply_quotes": [{"id": "other"}]}},
        {"type": "kp", "content": PATCH, "metadata": {"aiRequestId": "ok", "reply_quotes": [{"id": "p"}]}},
    ]
    case_record.CaseRecord(rt, 1).commit("把门拆下来当作踏板", PATCH, "ok")
    before = (rt.room_dir / "story_ledger.jsonl").read_bytes()
    assert list(legacy_turns(rt, rt.room_dir, messages)) == [(messages[3], messages[0], "room_hall")]
    for index, field in ((0, "private"), (3, "revealed_to"), (3, "target_role")):
        messages[index]["metadata"][field] = True
        assert not list(legacy_turns(rt, rt.room_dir, messages))
        del messages[index]["metadata"][field]
    quote = messages[3]["metadata"]["reply_quotes"][0]
    quote["excerpt"] = "另一条消息"
    assert not list(legacy_turns(rt, rt.room_dir, messages))
    del quote["excerpt"]
    (rt.room_dir / "messages.json").write_text(json.dumps(messages))
    facts = scene(rt, 2, old, request="我上楼")
    assert "木板" in facts.directive() and "梯子" not in facts.directive()
    assert (rt.room_dir / "story_ledger.jsonl").read_bytes() == before
    rt.room_info["dialogue_epoch"] = "other"
    assert not list(legacy_turns(rt, rt.room_dir, messages))
    rt.room_info.pop("dialogue_epoch")
    upgraded = record(facts, "雨停了。")
    monkeypatch.setattr("trpg_server.agents.kp_scene_facts.legacy_turns", lambda *a: pytest.fail("re-read transcript"))
    assert "木板" in scene(rt, 2, upgraded).directive()


def test_upgrade_unchanged_graph_only_without_transcript(rt):
    pair = [{"role": "user", "speaker": {"user_id": 1}, "content": "架梯子"},
            {"role": "assistant", "content": "梯子已架好。", "graph_progress": kp_agency.progress_key(rt.narrative)}]
    assert "梯子已架好" in scene(rt, 2, pair).directive()
    rt.narrative["location"] = "room_cellar"
    assert not scene(rt, 2, pair).directive()


def test_repaired_step_is_not_reset_by_later_player_or_narration(rt):
    facts = scene(rt, 2, record(scene(rt), PATCH), request="去二楼")
    reason = "旋梯第四级踏板缺失，需攀爬越过空当"
    assert "木板" in facts.check_guard({"reason": reason, "skill": "攀爬"})
    repeated = ("螺旋梯从屋子靠墙那头盘上去，铁踏板一级一级没进头顶的暗里，中间的梯柱上一层浮灰，摸上去发涩。"
                "数到第四级，踏板没了，两头的螺栓眼还留在梯柱上，中间空出一段比小腿还宽的空当。")
    reviewed = facts.review(repeated)
    assert "木板" in reviewed and "空出一段" not in reviewed
    assert reviewed.startswith(repeated.split("。")[0])
    changed = "木板已被人拆掉，两头的螺栓眼还留在梯柱上。请重新铺木板并进行力量检定。"
    assert facts.review(changed) == changed
    quoted = "【NPC：守卫】你还不知道？请重新铺木板并进行力量检定。"
    assert facts.review(quoted) == quoted
    facts.observe(changed)
    assert not facts.check_guard({"reason": reason})


@pytest.mark.parametrize("reason", [
    "旋梯已补好，但木板断裂，需攀爬越过空当", "背着重物跨过第四级踏板", "沿受损的旋梯负重上楼",
    "伤员攀爬旋梯", "黑暗中看不清木板，攀爬楼梯", "搬运尸体通过旋梯", "爬上旋梯后避开机关",
])
def test_repair_does_not_waive_new_stair_hazard(rt, reason):
    facts = scene(rt, 2, record(scene(rt), PATCH), request="上楼")
    assert not facts.check_guard({"skill": "攀爬", "reason": reason})


def test_room_roll_and_manual_target_stop_before_dice_but_keep_new_hazard(dialogue, table, monkeypatch):
    """Three chat turns with the provider, voice and dice client mocked."""
    from test_multiplayer_pace import mark, status
    from trpg_server.agents import runtime, turn_pipeline

    dialogue.turn("把门拆下来当作踏板", PATCH)
    reason = "旋梯第四级踏板缺失，需攀爬越过空当"
    same = {"skill": "敏捷", "reason": reason, "player_name": "沈知还"}
    script = Script([(ROOM, same)], [(RAW, {"skill": "敏捷", "reason": reason, "target": 75})])
    script.text = "木板还在原位。"
    monkeypatch.setattr(turn_pipeline, "run_agent_completion", runtime.run_agent_completion)
    monkeypatch.setattr(turn_pipeline, "_post_ai_request", lambda *a, **kw: script)
    source = say(table.b, "我踩着木板往上走")
    answer = ask(table.b, "我踩着木板往上走", [source["id"]], "other-turn-1", publish_reply=True)
    assert "木板" in answer
    assert not table.requests
    assert len(script.replies) == 2
    assert all("楼梯缺口已用木板补作踏板" in reply["error"] for reply in script.replies)
    token = status(table.a)["id"]
    mark(table.a, token, "ready")
    mark(table.b, token, "ready")
    script = Script([(ROOM, {**same, "reason": "背着伤员通过旋梯，负重增加"})])
    script.text = "你扶住了栏杆。"
    source = say(table.b, "我背着伤员通过旋梯")
    ask(table.b, "我背着伤员通过旋梯", [source["id"]], "other-turn-2", publish_reply=True)
    assert len(table.requests) == 1
