from types import SimpleNamespace

import pytest
from test_narrative_tools import _context
from trpg_server.agents import kp_continuity as kp
from trpg_server.agents.narrative.model import NarrativeBundle, NarrativeNode
from trpg_server.agents.narrative.prompt_v2 import render_state_summary
from trpg_server.agents.narrative.state_store import apply_event, load_narrative_state, save_narrative_state
from trpg_server.agents.structured_output import StructuredKPResponse
from trpg_server.agents.tools.narrative import move_to_location


@pytest.mark.parametrize("text", [
    "按照原计划把这一家抓住后前往并搭乘18号的火车", "带他们走", "去村里抓人",
    "不要去地下室", "抓人", "向他打听地下室", "我想在这里设伏", "能不能去地下室？",
])
def test_no_unrelated_chapter(tmp_path, text):
    ctx = _context(tmp_path)
    ctx.request_content = text
    ctx.tool_state = {"kp_route": kp.route(text)}
    result = move_to_location({"location": "room_cellar"}, ctx)
    assert not result["moved"]
    assert load_narrative_state(ctx.room_dir)["location"] == "room_hall"


def test_named_destination_and_one_move(tmp_path):
    ctx = _context(tmp_path)
    ctx.request_content = "前往地下室抓人"
    ctx.tool_state = {"kp_route": kp.route(ctx.request_content)}
    assert move_to_location({"location": "room_cellar"}, ctx)["moved"]
    assert not move_to_location({"location": "room_hall"}, ctx)["moved"]
    assert load_narrative_state(ctx.room_dir)["location"] == "room_cellar"


def test_group_move_keeps_separate_party(tmp_path):
    save_narrative_state(tmp_path, {"location": "a", "party_locations": {"p1":"a", "p2":"a", "p3":"b"}})
    apply_event(tmp_path, {"id":"evt", "kind":"move", "to":"c", "from":"a"})
    assert load_narrative_state(tmp_path)["party_locations"] == {"p1":"c", "p2":"c", "p3":"b"}


def test_knowledge_and_missing_clue():
    bundle = NarrativeBundle(nodes=[
        NarrativeNode(id="a", kind="location", title="仓库", completion={"clue":"z"}),
        NarrativeNode(id="x", kind="clue", title="黄铜徽章"),
        NarrativeNode(id="y", kind="clue", title="银色戒指")])
    state = {"location":"a", "pc_state":{"p":{"name":"甲"}, "q":{"name":"乙"}},
             "pc_known_clues":{"p":["x"], "q":["y"]}, "revealed_clues":["x", "y"]}
    summary = render_state_summary(state, bundle)
    assert "黄铜徽章（仅甲）" in summary and "银色戒指（仅乙）" in summary
    assert "未满足" in kp.guidance("查看", bundle, state, "standard")
    result, flags = kp.review("大家都知道黄铜徽章。雨还在下。", "查看", [], bundle, state, "standard")
    assert result == "雨还在下。" and "private_clue" in flags
    state["pc_known_clues"]["q"].append("x")
    assert not kp.review("桌上有黄铜徽章。", "查看", [], bundle, state, "standard")[1]


def test_agency_repeat_and_npc():
    old = "寒风掠过空荡荡的街道，窗纸簌簌作响。"
    lines = "【旁白】" + old + "你们决定烧掉房子。门开了。老张开口说话。\n【NPC:小林】你们决定了吗？"
    state = {"npc_state":{"n":{"name":"老张","alive":False}}}
    result, flags = kp.review(lines, "观察", [{"role":"assistant","content":old}], None, state, "standard")
    assert result == "【旁白】门开了。\n【NPC:小林】你们决定了吗？"
    assert flags == {"repeat", "agency", "npc_conflict"}
    assert not kp.review("你决定烧掉房子。", "烧掉房子", [], None, {}, "standard")[1]


def test_structured_response_cannot_end_by_fiat():
    ctx = SimpleNamespace(tool_state={"kp_route":"stay"}, request_content="抓人")
    reply = StructuredKPResponse("门开了。", state_updates={"completed":True, "ending_reached":True,
                                  "active_scene_id":"end", "items":["a"]}, next_scene="end")
    bundle = NarrativeBundle(nodes=[NarrativeNode(id="a",kind="location"), NarrativeNode(id="end",kind="ending")])
    result = kp.validate_transition(reply,ctx,bundle,{"location":"a"},{})
    assert result.next_scene is None and not result.state_updates


def test_unknown_destination_does_not_advertise_chapter_exits():
    from test_narrative_tools import _bundle
    from trpg_server.agents.narrative.prejudge import TurnContract
    state = {"kp_route":"named"}
    c = TurnContract("move", 0.95, "room_hall", reachable_exits=({"target_id":"room_cellar"},),
                     allowed=({"action":"move_to_location","id":"room_cellar"},))
    new = kp.restrict_route("去村里抓人", _bundle(), c, state)
    assert not new.reachable_exits and not new.allowed and state["kp_route"] == "stay"
    assert "出口" not in render_state_summary({"location":"room_hall"}, _bundle(), show_exits=False)


def test_prose_cannot_replay_trip():
    text, flags = kp.review("你们又回到了第一座农场。远处传来了犬吠。", "带他们走", [], None, {},
                            "standard", stationary=True)
    assert "农场" not in text and flags == {"unconfirmed_move"}


def test_voice_gets_reviewed_text(tmp_path, monkeypatch):
    import test_hint_guard as helper
    from trpg_server.agents import turn_pipeline as pipeline
    helper._write_room(tmp_path, suggestions_enabled=False)
    client = helper._app(tmp_path).test_client()
    helper._login(client)
    helper._stub_pipeline(monkeypatch, "你们决定烧掉房子。" + helper.LEAKY_REPLY)
    voiced = []
    def capture(text, **kw):
        voiced.append(text)
        return {"content":text, "voice":None}
    monkeypatch.setattr(pipeline, "prepare_voice", capture)
    r = client.post("/api/chat", json={"room_id":"r-1","content":"抓人"}, headers={"X-CSRF-Token":"csrf"})
    assert r.status_code == 200 and voiced == [r.json["content"]]
    assert "烧掉" not in voiced[0] and "十字架凹槽" not in voiced[0]


@pytest.mark.parametrize("text,target,title",[
    ("按照原计划把阿布拉莫夫一家抓住后前往并搭乘18号的火车","module_012","3.2 第一座农场"),
    ("带他们走","module_015","4.1 到达"),
    ("去村里抓人","module_016","4.2 令人吃惊的到访"),
])
def test_recorded_chapter_choices(text,target,title):
    bundle = NarrativeBundle(nodes=[NarrativeNode(id=target,kind="location",title=title)])
    ctx = SimpleNamespace(tool_state={"kp_route":kp.route(text)}, request_content=text)
    kp.restrict_route(text,bundle,None,ctx.tool_state)
    assert kp.move_error(ctx,[target,title])["code"] == "action_before_travel"


def test_verbosity_preserves_new_facts_and_recap():
    intro = "壳上的刻痕在光下清晰可辨。"
    text = "屋" * 281 + "。雨依旧下着。钥匙就在桌上。"
    result, flags = kp.review(text, "查看", [], None, {}, "concise")
    assert "雨依旧" not in result and "钥匙就在桌上" in result and "length" in flags
    assert kp.review(intro, "请复述", [{"role":"assistant","content":intro}], None, {}, "standard")[0] == intro
