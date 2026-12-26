"""Regression cases from the street notice, alley and hotel, using synthetic fixtures."""
import pytest
from test_hint_guard import _reset_response_caches

from test_dialogue_turn import dialogue, _assert_addressee
from test_post_office_travel import ctx, _town
from test_post_office_turn import town
from test_kp_reply_quotes import room, ask, say, save
from trpg_server.agents import kp_continuity as kp, scene_travel as travel
from trpg_server.agents.kp_dialogue import Dialogue
from trpg_server.agents.narrative.model import NarrativeNode
from trpg_server.agents.narrative.state_store import load_narrative_state, save_narrative_state
from trpg_server.agents.narrative.store import save_bundle
from trpg_server.agents.tools.narrative import update_npc_state


STREET = "街对面的电线杆上有个裹着旧大衣的年轻女人，正踮着脚往木桩上钉海报，手指冻得发红，一叠纸夹在臂弯里被风掀起角。她回头看你们一眼，又低下头继续敲。"
NOTICE = ("韩川跨过街心，靴底在压实了的雪上压出一串深印。那女人正举着锤子敲钉子，听见脚步回身，锤子停在半空。"
          "她围巾上落满雪粒。你们走近才看清她钉的是寻人启事——纸上的男人穿着工装，名字那栏印着“刘易斯”。"
          "“你们不是镇上的。”她把锤子收进袖口。")
ALLEY = "佩斯利把手里的传单对折，转身走进报社后面的夹道。那里散落着油墨桶。"


@pytest.mark.parametrize("name", ["她", "女人", "那个女人", "那位年轻女子"])
def test_untagged_street_contact(dialogue, name):
    dialogue.turn("我走到窗前。", STREET, client=dialogue.b)
    dialogue.turn("上去跟女人说话", NOTICE)
    dialogue.turn(f"低声跟{name}说，我们的朋友也失踪了。", "她听完，握紧了锤子。")
    _assert_addressee(dialogue, "女人")


@pytest.mark.parametrize("line", [
    "海报上有个年轻女人，正踮着脚看向你。", "照片上有个年轻女人，正举着锤子。",
    "店员告诉你：“街对面有个年轻女人正举着锤子。”", "你回忆起她的模样。那女人正举着一封信。",
])
def test_images_and_reports_do_not_supply_actor(dialogue, line):
    dialogue.turn("我仔细辨认。", line)
    dialogue.turn("跟她说，我们也在找人。")


def _turn(room, client, text, answer=None):
    source = say(client, text)
    request_id = "ai-encounter-" + source["id"]
    room.answer = answer or "不应进入模型。"
    count = len(room.calls)
    output = ask(client, text, [source["id"]], request_id)
    assert len(room.calls) == count + (answer is not None), output
    save(client, output, request_id)
    return output


def test_follow_previous_actor_from_origin_only(town):
    _turn(town, town.a, "去邮局", "邮局里有几个人正在排队。")
    _turn(town, town.b, "我也快步跟上", "窗外积着雪。")
    assert load_narrative_state(town.directory)["party_locations"] == {"1": "105", "2": "105"}
    assert "跟上谁" in _turn(town, town.a, "跟过去")


def test_unverified_chase_does_not_move_anyone(town):
    _turn(town, town.a, "我向门口看。", "楼梯口的脚步声往下退，接着静了下来。")
    assert "跟上谁" in _turn(town, town.a, "快步跟上")
    assert load_narrative_state(town.directory)["location"] == "104"


def test_witnessed_departure_has_one_open_destination(town):
    _turn(town, town.a, "我看向门外。", "那男人冲进杜汉姆酒店大堂。")
    _turn(town, town.a, "快步跟上", "大堂里亮着灯。")
    assert load_narrative_state(town.directory)["party_locations"] == {"1": "103", "2": "104"}


def test_alley_is_not_a_trip_to_the_newspaper_building(town):
    save_narrative_state(town.directory, {"location": "102", "party_locations": {"1": "102", "2": "102"}})
    _turn(town, town.a, "能找个安静的地方说话吗？", ALLEY)
    _turn(town, town.a, "跟过去", "佩斯利把手放回口袋。")
    assert "夹道" in town.calls[-1] and "局部" in town.calls[-1]
    _turn(town, town.b, "一起跟过去", "她朝墙边让了一步。")
    assert "局部" in town.calls[-1]
    state = load_narrative_state(town.directory)
    assert state["party_locations"] == {"1": "102", "2": "102"}
    assert "106" not in state['visit_log']


@pytest.mark.parametrize("command", ["检查一下313房间还有什么东西", "直觉告诉我一定还有遗漏的东西，我要孤注一掷侦察313"])
def test_cannot_search_another_room(town, command):
    save_narrative_state(town.directory, {"location": "104", "party_locations": {"1": "103", "2": "104"}, "party_split": True})
    result = _turn(town, town.a, command)
    assert "搜查" in result
    assert load_narrative_state(town.directory)["party_locations"]["1"] == "103"


@pytest.mark.parametrize("text", ["问一下313在哪", "查看313房间的照片", "检查一下口袋", "翻看邮局的记录", "继续调查今天的事"])
def test_inspecting_a_report_is_not_remote_search(ctx, text):
    travel.prepare_trip(ctx, text)
    assert not ctx.tool_state.get("travel_block")


def test_no_party_teleport_from_same_turn_prose(town):
    save_narrative_state(town.directory, {"location":"104", "party_locations":{"1":"102","2":"104"}, "party_split":True})
    output = _turn(town, town.a, "我停下脚步。", "沈知还站在你身后，低头看着那张传单。")
    assert "沈知还站在" not in output
    assert "313" not in output
    assert load_narrative_state(town.directory)["party_locations"] == {"1":"102","2":"104"}


def test_corner_to_lobby_is_not_just_looking(town):
    output = _turn(town, town.a, "我看向门口。", "韩川一步跨下两级台阶，脚下没打滑，人已经顺着楼梯井转到了大堂。")
    assert "转到了大堂" not in output
    assert load_narrative_state(town.directory)["location"] == "104"


def test_bystanders_cannot_forge_a_following_action(ctx):
    runtime = travel.prepare_trip(ctx, "我看看。")
    for request, line in [("我看看。", "“那人冲进杜汉姆酒店大堂。”"), ("我看看。", "如果那人冲进杜汉姆酒店大堂，会被拦下。")]:
        dialogue = Dialogue(runtime, 1, [])
        dialogue.bind_scene(ctx.tool_state)
        dialogue.observe(request, line)
        assert not dialogue.checkpoint().get("trail")
    assert kp.route("上去跟女人说话") == "stay"


def test_known_contact_at_alley_does_not_move_to_newspaper(ctx):
    graph = _town()
    graph.nodes.append(NarrativeNode(id="paisley", kind="npc", title="佩斯利", parent="102"))
    save_bundle(ctx.scenarios_dir/"s1", graph)
    save_narrative_state(ctx.room_dir, {"location":"102","party_locations":{"1":"102"},"npc_state":{"paisley":{"location":"102","visible":True}}})
    rt = travel.prepare_trip(ctx, "我等她。")
    first = Dialogue(rt, 1, [])
    first.bind_scene(ctx.tool_state)
    first.observe("",ALLEY)
    ctx.tool_state = {}
    history = [{"role":"assistant", "dialogue_state":first.checkpoint()}]
    rt = travel.prepare_trip(ctx, "跟过去", history=history)
    follow = Dialogue(rt, 1, history)
    follow.bind_scene(ctx.tool_state)
    assert ctx.tool_state["scene_detail"] == "夹道"
    ctx.request_content = "跟过去"
    ctx.tool_state["kp_route"] = "stay"
    assert "error" not in update_npc_state({"npc":"佩斯利","location":"《公报》报社后夹道", "value":1}, ctx)
    assert "error" in update_npc_state({"npc":"佩斯利","location":"106"}, ctx)
    assert load_narrative_state(ctx.room_dir)["npc_state"]["paisley"]["location"] == "102"


def test_link_self_introduction_to_later_named_actions(dialogue):
    dialogue.turn("我走到窗前。", STREET)
    dialogue.turn("我看看她的反应。", "她抿了一下冻得发白的嘴唇，锤子柄在袖口里转了半圈，才开口：“佩斯利。佩斯利·刘易斯。”")
    dialogue.turn("我点点头。", "佩斯利把寻人启事抽出来。她抬头看向你。")
    dialogue.turn("低声跟她说，我朋友也失踪了。", "她停下手中的活。")
    _assert_addressee(dialogue, "佩斯利")


def test_cannot_treat_another_investigators_location_as_ones_own(town):
    graph = _town()
    graph.nodes[0].aliases.append("皮质公文包")
    save_bundle(town.scenario, graph)
    save_narrative_state(town.directory, {"location":"104", "party_locations":{"1":"103","2":"104"}, "party_split":True})
    _turn(town, town.b, "我翻查房间。", "书桌上搁着一只皮质公文包。")
    assert "物品" in _turn(town, town.a, "看一下公文包里面有什么，纸张写的什么")
    _turn(town, town.a, "看看我手里的公文包", "你打开手里的包。")
    assert load_narrative_state(town.directory)["party_locations"]["1"] == "103"


def test_not_all_players_can_be_named_in_the_same_alley(town):
    save_narrative_state(town.directory, {"location":"104","party_locations":{"1":"102","2":"104"},"party_split":True})
    output = _turn(town, town.a, "我在街口等着。", "佩斯利目光在韩川和沈知还之间转了一圈。")
    assert "沈知还" not in output
    assert "分开" in output


def test_temporary_npc_cannot_write_graph_state(ctx):
    ctx.tool_state = {"temporary_contacts": ["马丁"]}
    result = update_npc_state({"npc": "马丁", "location": "106", "visible":True}, ctx)
    assert result["temporary"] and not result["updated"]
    assert not load_narrative_state(ctx.room_dir)["npc_state"]


@pytest.mark.parametrize("text", ["我对照两份说法。", "我对照旧报纸上的说明。", "核对寻人启事和电报上的说法", "寻找使用说明书。"])
def test_comparing_reports_is_not_direct_speech(dialogue, text):
    dialogue.turn(text, "两张纸上的日期并不相同。")
