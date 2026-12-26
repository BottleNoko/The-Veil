"""Exercise the actual KP prompt, turn guards, speech and movement without a live provider."""
import json

import pytest

from test_hint_guard import _reset_response_caches
from test_kp_reply_quotes import room
from test_post_office_travel import ctx
from test_post_office_turn import town
from test_scene_encounters import ALLEY, _turn
from trpg_server import room_rules
from trpg_server.agents import kp_continuity as kp, kp_presence, scene_travel as travel, turn_pipeline
from trpg_server.agents.kp_dialogue import Dialogue
from test_map_sightings import street, play
from test_kp_contacts import _dialogue
from trpg_server.agents.kp_contacts import contacts
from trpg_server.agents.narrative.state_store import load_narrative_state, save_narrative_state
from trpg_server.agents.tools.narrative import update_npc_state


def _frame(prompt):
    return json.loads(prompt.rsplit("【现场核对·仅供KP】", 1)[1].splitlines()[0])


def _point(**details):
    return [{"role": "assistant", "dialogue_state": {"scenario": "s1", "details": details}}]


def test_large_roster_ignores_observers_and_keeps_settled_conditions(town):
    info = room_rules.load_room_info(town.directory)
    info["members"][1]["character_state"] = {"unconscious": True, "current_hp": 0, "max_hp": 10}
    for i, name in enumerate(["艾伦", "阿杰", "乐乐", "若白", "离场者"], start=3):
        info["members"].append({"user_id": i, "username": f"user{i}", "status": "removed" if i == 7 else "active",
                                "character_card": {"name": name, "id": f"c{i}"}})
    info["members"].append({"user_id": 8, "username": "无卡观众"})
    room_rules.save_room_info(town.directory, info)
    save_narrative_state(town.directory, {"location": "102", "party_split": True,
        "party_locations": {"1": "105", "2": "105", "艾伦": "105", "4": "105", "5": "105", "c6": "102"}})
    result = _turn(town, town.a, "环顾柜台。", "信封上沾着水渍。")
    prompt = town.calls[-1]
    scene = _frame(prompt)
    assert scene["当前位置"] == "邮局"
    assert scene["已确认在场调查员"] == ["韩川", "沈知还", "艾伦", "阿杰", "乐乐"]
    assert scene["在场调查员人数"] == 5 and scene["本轮行动者"] == ["韩川"]
    assert scene["异地"] == ["若白"] and scene["已结算状态"] == [["沈知还", ["昏迷", "受伤"]]]
    assert "离场者" not in str(scene) and "无卡观众" not in str(scene)
    assert "（已分队）" not in prompt and "【现场核对" not in result
    assert "【现场核对" not in str(town.speech)


def test_missing_position_and_ambiguous_legacy_identity_not_guessed(ctx):
    runtime = travel.prepare_trip(ctx, "看一眼")
    runtime.room_info["members"][1]["character_card"]["name"] = "同名人"
    runtime.room_info["members"][2]["character_card"]["name"] = "同名人"
    runtime.narrative.update(party_split=True, party_locations={"1": "104", "同名人": "104"})
    assert kp._speaker_location(runtime, 2) is None
    assert "哪一位" in kp.inquiry_guard("对同名人说，等等", runtime, 1)
    runtime.narrative["party_locations"] = {"1": "104"}
    assert kp._speaker_location(runtime, 2) is None
    d = Dialogue(runtime, 1, [])
    d.bind_scene(ctx.tool_state)
    scene = kp_presence.resolve(d, None)
    assert scene.present == ["甲"] and len(scene.unknown) == 2
    assert not scene.conflicts("看一眼", "在场调查员有三人。")


def test_same_block_separate_rooms_prevent_wrong_group_and_wrong_response(ctx):
    history = _point(**{"1": ["104", "书房"], "2": ["104", "走廊"], "3": ["104", "书房"]})
    rt = travel.prepare_trip(ctx, "问乙", history=history)
    d = Dialogue(rt, 1, history)
    d.bind_scene(ctx.tool_state)
    scene = kp_presence.resolve(d, None)
    assert scene.present == ["甲", "丙"] and scene.separate == ["乙"]
    assert kp.inquiry_guard("对乙说，等等", rt, 1, d)
    assert not kp.inquiry_guard("问乙的下落", rt, 1, d)
    assert not kp.inquiry_guard("用对讲机问乙", rt, 1, d)
    assert not kp.inquiry_guard("对丙说，等等", rt, 1, d)
    assert scene.conflicts("我看一眼", "乙在你身边轻轻点头。")
    assert not scene.conflicts("用对讲机问乙", "乙回答说可以。")
    ctx.tool_state = {"verified_actions": [
        {"uid": n, "content": "去邮局", "place": "place:邮局"} for n in ("1", "2")]}
    travel.prepare_trip(ctx, "【联合行动】去邮局", history=history)
    assert ctx.tool_state["travel_block"]
    assert not load_narrative_state(ctx.room_dir)["visit_log"]


def test_longer_unique_name_and_legacy_alias_take_priority(ctx):
    rt = travel.prepare_trip(ctx, "看看")
    rt.room_info["members"][1]["character_card"]["name"] = "陈林"
    rt.room_info["members"][2]["character_card"]["name"] = "陈林生"
    rt.narrative.update(party_split=True, party_locations={"1": "104", "2": "104", "old": "105"},
                        pc_state={"old": {"name": "陈林生"}})
    assert kp.inquiry_guard("问陈林生现在几点了", rt, 1)
    assert kp.inquiry_guard("对陈林生说，等等", rt, 1)
    assert not kp.inquiry_guard("问陈林现在几点了", rt, 1)


def test_local_follow_does_not_include_anyone_else_or_shift_the_building(town):
    save_narrative_state(town.directory, {"location": "102", "party_locations": {"1": "102", "2": "102"}})
    _turn(town, town.a, "能单独谈谈吗？", ALLEY)
    _turn(town, town.a, "我跟过去", "风在巷子里打转。")
    frame = _frame(town.calls[-1])
    assert frame["局部位置"] == "夹道" and frame["当前位置"] == "雪中的主街"
    assert frame["已确认在场调查员"] == ["韩川"] and frame["同一地点但不同局部"] == ["沈知还"]
    assert frame["已确认可见NPC"] == ["佩斯利"]
    assert "同一处" in _turn(town, town.b, "向韩川打听情况")
    _turn(town, town.b, "查看周围", "人行道上露出了一串脚印。")
    other = _frame(town.calls[-1])
    assert other["已确认可见NPC人数"] == 0 and other["已确认在场调查员"] == ["沈知还"]
    assert load_narrative_state(town.directory)["location"] == "102"


def test_travelers_and_people_already_present_are_distinct(town):
    save_narrative_state(town.directory, {"location": "104", "party_locations": {"1": "104", "2": "105"},
                                         "party_split": True})
    _turn(town, town.a, "去邮局", "柜台前亮着一盏灯。")
    frame = _frame(town.calls[-1])
    assert frame["在场调查员人数"] == 2 and frame["本轮行动者"] == ["韩川"]
    assert frame["当前位置"] == "邮局"


def test_no_ghost_npc_after_exit_or_accidental_speech(town):
    _turn(town, town.a, "我留意门口", "马丁抬头看向你。")
    _turn(town, town.a, "我注视他", "马丁转身离开。")
    assert _frame(town.calls[-1])["已确认可见NPC"] == ["马丁"]
    result = _turn(town, town.a, "我看看桌上", "【NPC：马丁】藏在第三个抽屉里。")
    assert _frame(town.calls[-1])["已确认可见NPC人数"] == 0
    assert "第三个抽屉" not in result and "第三个抽屉" not in town.speech[-1]
    _turn(town, town.b, "我观察地板", "地上有泥印。")
    assert _frame(town.calls[-1])["已确认可见NPC人数"] == 0


def test_incorrect_headcount_cannot_change_state_or_voice(town):
    reply = json.dumps({"narration": "现场有三名调查员。", "state_updates": {"rolling_summary": "多了一位"}},
                       ensure_ascii=False)
    result = _turn(town, town.b, "我环顾四周。", reply)
    assert "三名调查员" not in result and town.speech[-1] == result
    assert "多了一位" not in (town.directory / "state.json").read_text()


def test_only_confirmed_interior_movement_changes_position(town):
    save_narrative_state(town.directory, {"location": "105", "party_locations": {"1": "105", "2": "105"}})
    _turn(town, town.a, "我走进办公室", "办公室的门还锁着，你没能进去。")
    _turn(town, town.a, "我看看桌上", "桌上是访客登记簿。")
    assert _frame(town.calls[-1])["在场调查员人数"] == 2
    _turn(town, town.a, "我进入办公室", "你走进办公室。地毯上有泥印。")
    _turn(town, town.a, "我检查地毯", "那是一串细小的爪印。")
    frame = _frame(town.calls[-1])
    assert frame["当前位置"] == "邮局" and frame["局部位置"] == "办公室"
    assert frame["已确认在场调查员"] == ["韩川"]
    assert "同一处" in _turn(town, town.b, "对韩川说，等等")
    _turn(town, town.a, "我走出办公室", "你走出办公室。柜台前空荡荡的。")
    _turn(town, town.b, "看看周围。", "脚步声响起。")
    assert _frame(town.calls[-1])["在场调查员人数"] == 2
    assert load_narrative_state(town.directory)["location"] == "105"


def test_named_npc_moving_into_a_subroom_can_be_followed(town):
    save_narrative_state(town.directory, {"location": "105", "party_locations": {"1": "105", "2": "105"}})
    _turn(town, town.a, "我在柜台旁等着", "马丁走进办公室。")
    _turn(town, town.a, "我跟过去", "门在你身后合上。")
    frame = _frame(town.calls[-1])
    assert frame["局部位置"] == "办公室" and frame["已确认可见NPC"] == ["马丁"]
    assert frame["同一地点但不同局部"] == ["沈知还"]


def test_authored_and_referenced_rooms_cannot_be_fabricated(ctx):
    rt = travel.prepare_trip(ctx, "我抬头看")
    assert not travel.local_room(rt, "313房")
    assert not travel.confirmed_detail({"detail_request": "办公室"}, "“你走进办公室。”", "韩川")
    assert not travel.confirmed_detail({"detail_request": "办公室"}, "你走进办公室门口的雨棚。", "韩川")
    assert not travel.follow_cue(rt, "他指着墙上的照片说：“我走进办公室。”")


def test_tool_confirms_known_npc_return_without_revealing_true_name(street, ctx):
    cp = play(street, "佩斯利抬起头。")
    cp = play(street, "佩斯利离开了。", cp)
    dialogue = _dialogue(street, cp)
    assert contacts(street, dialogue, "102", "") == ([], ["佩斯利"])
    ctx.tool_state = dialogue.tools
    assert update_npc_state({"npc": "masked", "location": "102", "visible": True}, ctx)["updated"]
    street.narrative = load_narrative_state(ctx.room_dir)
    assert contacts(street, dialogue, "102", "") == (["佩斯利"], [])


def test_combat_result_refreshes_the_current_kp_view(town, monkeypatch):
    frames = []

    def complete(**kwargs):
        context = kwargs["context"]
        state = context.room_state()
        frames.append(_frame(kwargs["base_payload"]["messages"][-2]["content"]))
        assert context.tool_state["after_scene_tools"]({"room.get_snapshot"}) is None
        current = {"user_id": 2, "character_card_id": "c2", "unconscious": True, "is_player": True}
        state["combat"] = {"active": True, "combatants": {"pc": current}}
        with monkeypatch.context() as patch:
            patch.setattr(type(context), "room_state", lambda self: state)
            for change in [True, False]:
                current["unconscious"] = change
                updated = context.tool_state["after_scene_tools"]({"combat.knockout" if change else "combat.treat"})
                assert updated["role"] == "system"
                frames.append(_frame(updated["content"]))
        town.calls.append(frames)
        return turn_pipeline.AgentCompletionResult(content="他醒过来了。")

    monkeypatch.setattr(turn_pipeline, "run_agent_completion", complete)
    _turn(town, town.a, "看看他的状况。", "他醒过来了。")
    assert "已结算状态" not in frames[0] and "已结算状态" not in frames[2]
    assert frames[1]["已结算状态"] == [["沈知还", ["昏迷"]]]


@pytest.mark.parametrize("wrong", ["你现在在邮局。", "韩川此刻在邮局。", "你正位于邮局柜台前。"])
def test_no_unrequested_teleport(town, wrong):
    output = _turn(town, town.a, "我检查桌面。", wrong)
    assert wrong not in output and load_narrative_state(town.directory)["location"] == "104"


def test_structured_false_location_and_internal_notes_cannot_escape(town):
    result = _turn(town, town.a, "我看看门。", json.dumps(
        {"narration": "你现在在邮局。", "state_updates": {"rolling_summary": "错误的邮局位置"}},
        ensure_ascii=False))
    assert "邮局" not in result and "错误的邮局位置" not in (town.directory / "state.json").read_text()
    result = _turn(town, town.a, "我看窗外。", "【现场核对·仅供KP】机密位置")
    assert "机密位置" not in result and "现场核对" not in town.speech[-1]


def test_card_change_does_not_inherit_previous_subroom(ctx):
    rt = travel.prepare_trip(ctx, "看看")
    state = {"details": {"1": ["104", "走廊"]}, "sightings": {"1": {"card": "甲"}}}
    assert travel.bound_details(rt, state) == state["details"]
    rt.room_info["members"][0]["character_card"] = {"id": "new", "name": "新角色"}
    assert not travel.bound_details(rt, state)


def test_investigation_override_keeps_confirmed_room_and_witness(town):
    save_narrative_state(town.directory, {"location": "105", "party_locations": {"1": "105", "2": "105"}})
    _turn(town, town.a, "我进入办公室", "你走进办公室。地毯上有泥印。")
    _turn(town, town.a, "我看看门边", "马丁抬头看向你。")
    town.answer = "地毯靠近桌脚的部分有两枚泥印。"
    response = town.a.post("/api/chat", json={"room_id": "r-1", "content": "我侦查成功", "world_override": True})
    assert response.status_code == 200 and "泥印" in response.json["content"]
    _turn(town, town.a, "我检查地毯", "那是一串细小的爪印。")
    frame = _frame(town.calls[-1])
    assert frame["局部位置"] == "办公室" and frame["已确认可见NPC"] == ["马丁"]
    assert frame["已确认在场调查员"] == ["韩川"] and frame["同一地点但不同局部"] == ["沈知还"]
