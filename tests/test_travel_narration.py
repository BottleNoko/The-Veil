"""Only the confirmed party can be narrated moving to the post office."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from trpg_server.agents.travel_narration import travel_guidance, travel_conflict


@pytest.fixture
def trip():
    runtime = SimpleNamespace(
        room_info={"members": [
            {"user_id": n, "character_card": {"name": name, "id": f"card-{n}"}}
            for n, name in enumerate(("沈知还", "韩川", "Edward"), 1)
        ]},
        location_id="post",
        narrative={"location": "post", "party_split": True,
                   "party_locations": {"沈知还": "post", "2": "hidden_lab", "card-3": "hidden_lab"}})
    tools = dict(kp_moved=True, kp_arrival="邮局：遗失的电报", scene_party=["沈知还"], scene_actor="沈知还")
    return runtime, tools


@pytest.mark.parametrize("answer", [
    "三个人踩着被雪压实的路面往街心走。",
    "【旁白】你们三个人踩着积雪一路往前走。", "你们并肩走进邮局。",
    "韩川和沈知还一同抵达邮局。", "沈知还、韩川和Edward 一起进入邮局。",
    "雪停了。Edward 也跟了上来。", "你和韩川一起赶到邮局。", "你们俩来到邮局。",
    "你们眼前是一面灰墙。", "韩川站在邮局的门外。", "你们一行三人已到达邮局。",
    "你们一行人走到邮局。", "沈知还、韩川和Edward 三人并肩走到邮局门口。"
])
def test_solo_rejects_invented_companions(trip, answer):
    runtime, tools = trip
    before = deepcopy(runtime.narrative)
    message = travel_conflict(answer, runtime, tools)
    assert "沈知还已抵达邮局" in message
    assert all(s not in message for s in ("韩川", "Edward", "hidden_lab", "遗失", "电报"))
    assert runtime.narrative == before


@pytest.mark.parametrize("answer", [
    "沈知还踩着积雪往街心走。", "邮差和警察一起进入邮局。", "邮局门口有三个人。",
    "三个人在柜台前排队。", "你看见三个人走进邮局。", "远处，三个人走过路口。",
    "【NPC:邮差】你们一起来到邮局。", "柜员说：“你们三个人走进邮局。”",
    "韩川也来了吗？", "如果韩川走进邮局，你能看见他。",
    "沈知还打算等韩川到达邮局。", "邮局里静悄悄的。"
])
def test_environment_dialogue_and_hypothetical_do_not_trigger(trip, answer):
    assert travel_conflict(answer, *trip) == ""


def test_confirmed_joint_travel_and_invalid_extra_member(trip):
    runtime, tools = trip
    tools["scene_party"] = ["沈知还", "2", "2", "card-3"]
    runtime.narrative["party_locations"]["2"] = "post"
    guidance = travel_guidance(runtime, tools)
    assert "2人" in guidance and "韩川" in guidance and "沈知还" in guidance
    assert "Edward" not in guidance and "hidden_lab" not in guidance
    assert not travel_conflict("沈知还和韩川一起走进邮局。", runtime, tools)
    assert not travel_conflict("你们两个人抵达邮局。", runtime, tools)
    assert travel_conflict("你们三人抵达邮局。", runtime, tools)
    assert travel_conflict("全队抵达邮局。", runtime, tools)
    assert travel_conflict("所有调查员都进入邮局。", runtime, tools)


def test_already_present_is_not_a_traveler(trip):
    runtime, tools = trip
    runtime.narrative["party_locations"]["2"] = "post"
    assert not travel_conflict("韩川站在邮局门口。", runtime, tools)
    assert not travel_conflict("你们一起朝窗外看去。", runtime, tools)
    assert travel_conflict("韩川和沈知还一起走进邮局。", runtime, tools)
    tools.update(kp_moved=False, kp_already_here=True)
    assert "不重演" in travel_guidance(runtime, tools)
    assert "已在邮局" in travel_conflict("你们三人又走进邮局。", runtime, tools)


def test_no_location_or_no_confirmed_move_is_not_a_travel_turn(trip):
    runtime, tools = trip
    for invalid in [dict(kp_moved=False), dict(travel_block="blocked"),
                    dict(scene_actor="absent"), dict(unassigned_actor=True)]:
        options = {**tools, **invalid}
        assert not travel_guidance(runtime, options)
        assert not travel_conflict("三个人走进邮局。", runtime, options)
    assert not travel_guidance(None, tools)
    assert not travel_conflict("三个人走进邮局。", None, tools)


def test_real_move_keeps_other_two_at_origin(trip, tmp_path):
    from test_narrative_tools import _context
    from trpg_server.agents.narrative.runtime import NarrativeRuntime
    from trpg_server.agents.scene_travel import prepare_party

    ctx = _context(tmp_path)
    ctx.user_id = 1
    ctx.tool_state = {}
    ctx.room_info = lambda: {"scenario_id": "s1", **trip[0].room_info}
    runtime = NarrativeRuntime.load(ctx)
    prepare_party(ctx, runtime)
    tools = ctx.tool_state
    move = runtime.move("room_cellar", actor=tools["scene_actor"], actors=tools["scene_party"],
                        roster=tools["scene_roster"])
    tools.update(kp_moved=move["moved"], kp_arrival=move["title"])
    runtime = NarrativeRuntime.load(ctx)
    expected = {"1": "room_cellar", "2": "room_hall", "3": "room_hall"}
    assert runtime.narrative["party_locations"] == expected
    assert "韩川" not in travel_guidance(runtime, tools)
    assert "沈知还已抵达地下室" in travel_conflict("三个人一起走进地下室。", runtime, tools)
    assert runtime.narrative["party_locations"] == expected
