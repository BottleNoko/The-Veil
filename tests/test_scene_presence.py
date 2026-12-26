import json

import pytest
import test_hint_guard as helper
from test_narrative_tools import _bundle, _context
from trpg_server.agents import kp_continuity as kp, turn_pipeline as pipeline
from trpg_server.agents.narrative.model import NarrativeEdge, NarrativeNode
from trpg_server.agents.narrative.runtime import NarrativeRuntime
from trpg_server.agents.narrative.state_store import save_narrative_state
from trpg_server.agents.narrative.store import save_bundle
from trpg_server.agents.structured_output import StructuredKPResponse
from trpg_server.agents.tools.narrative import move_to_location
from trpg_server.agents.tools.room import get_room_scenario_context


def bundle():
    b = _bundle()
    b.nodes.extend([
        NarrativeNode(id="zhang", kind="npc", title="老张", aliases=["张叔"]),
        NarrativeNode(id="clerk", kind="npc", title="店员"),
        NarrativeNode(id="liu", kind="npc", title="小刘"),
    ])
    b.edges.extend([NarrativeEdge(id="home", type="inhabits", from_id="zhang", to_id="room_cellar"),
                    NarrativeEdge(id="shop", type="inhabits", from_id="clerk", to_id="room_hall")])
    return b


@pytest.fixture
def runtime(tmp_path):
    ctx = _context(tmp_path)
    save_bundle(ctx.scenarios_dir / "s1", bundle())
    return NarrativeRuntime.load(ctx)


@pytest.mark.parametrize("request_text", ["询问老张怎么去地下室", "我去问张叔昨晚去了哪里", "向老张打听地下室", "我问老张：你从哪里来？"])
def test_away(runtime, request_text):
    assert kp.route(request_text) == "stay"
    result = kp.inquiry_guard(request_text, runtime, 1)
    assert "没有看到" in result and "地下室" not in result


def test_local_and_remote(runtime):
    assert kp.route("前往地下室问老张") != "stay"
    for text in ["向店员打听老张", "询问老张的位置", "打电话询问老张", "回忆老张的回答"]:
        assert kp.inquiry_guard(text, runtime, 1) is None
    assert "不能确认" in kp.inquiry_guard("问小刘今天几号", runtime, 1)
    for entry, blocked in [({"location":"room_hall"}, False),
                           ({"location":"room_hall","visible":False}, True),
                           ({"location":"room_hall","alive":False}, True)]:
        runtime.narrative["npc_state"] = {"zhang":entry}
        assert bool(kp.inquiry_guard("问老张", runtime, 1)) == blocked


def test_party(runtime):
    runtime.narrative.update(party_split=True, party_locations={"1":"room_cellar","2":"room_hall"})
    assert not kp.inquiry_guard("询问老张",runtime,1)
    assert kp.inquiry_guard("询问老张",runtime,2)
    assert "分开" in kp.inquiry_guard("询问老张",runtime,3)


def test_same_scene(tmp_path):
    ctx = _context(tmp_path)
    ctx.tool_state = dict(kp_route="move", kp_origin="room_hall", graph_enabled=True)
    ctx.request_content = "前往门厅"
    ctx.room_state = lambda: {"narrative":{"location":"room_hall"}}
    ctx.room_info = lambda: {"scenario_id":"s1","active_scene_id":"wrong"}
    assert get_room_scenario_context({},ctx)["scenario"]["active_scene_id"] == "room_hall"
    before = (ctx.room_dir/"state.json").read_bytes()
    assert move_to_location({"location":"门厅"}, ctx)["already_here"]
    assert not move_to_location({"location":"地下室"}, ctx)["moved"]
    assert (ctx.room_dir/"state.json").read_bytes() == before
    kp.restrict_route(ctx.request_content,_bundle(),None,ctx.tool_state)
    assert ctx.tool_state["kp_route"] == "stay"
    reply = StructuredKPResponse("门开了。",state_updates={"active_scene_id":"3"},next_scene="3")
    clean = kp.validate_transition(reply,ctx,_bundle(),{"location":"room_hall"},
                                   {"scene_manifest":[{"id":"3","module_id":"room_hall"}]})
    assert not clean.next_scene and not clean.state_updates


def test_http_inquiry(tmp_path, monkeypatch):
    helper._write_room(tmp_path, suggestions_enabled=False)
    directory = tmp_path/"rooms/r-1"
    info = json.loads((directory/"info.json").read_text())
    info.update(room_mode="scripted",scenario_id="s1",scenario_binding="required",active_scene_id="wrong")
    (directory/"info.json").write_text(json.dumps(info))
    scene = tmp_path/"scenarios/s1"
    scene.mkdir(parents=True)
    (scene/"scenario.json").write_text('{"id":"s1","modules":[]}')
    save_bundle(scene, bundle())
    save_narrative_state(directory, {"location":"room_hall","clock":{"turn":3}})
    client = helper._app(tmp_path).test_client()
    helper._login(client)
    helper._stub_pipeline(monkeypatch, "测试答复")
    spoken = []
    monkeypatch.setattr(pipeline, "prepare_voice", lambda text, **kw: spoken.append(text) or {})
    def send(text):
        r=client.post("/api/chat",json={"room_id":"r-1","content":text},headers={"X-CSRF-Token":"csrf"})
        assert r.status_code == 200, r.json
        return r.json
    answer = send("询问老张怎么去地下室")
    assert "没有看到" in answer["content"] and answer["token_count"] == 0
    assert spoken == [answer["content"]]
    assert "测试答复" in send("向店员打听老张")["content"]


def test_indirect_question_cannot_summon_subject(runtime):
    for line in ("【NPC:老张】我在这里。", "老张回答说，钥匙在这里。"):
        result, flags = kp.review(line, "向店员打听老张", [], runtime.bundle, runtime.narrative,
                                  "standard", stationary=True, runtime=runtime)
        assert "npc_conflict" in flags and "钥匙" not in result
    line = "【NPC:店员】我不知道老张去了哪里。"
    assert kp.review(line, "向店员打听老张", [], runtime.bundle, runtime.narrative,
                     "standard", stationary=True, runtime=runtime) == (line, set())
    assert kp.route("走到老张面前询问他") == "stay"
    assert kp.inquiry_guard("问老张为什么打电话", runtime, 1)
    assert kp.inquiry_guard("我问王先生，怎么回事", runtime, 1)


def test_party_character_keys(runtime):
    runtime.room_info["members"] = [{"user_id":1,"character_card":{"id":"p1","name":"周一"}},
                                    {"user_id":2,"character_card":{"id":"p2","name":"周二"}}]
    runtime.narrative.update(party_split=True, party_locations={"p1":"room_cellar","p2":"room_hall"})
    assert not kp.inquiry_guard("询问老张", runtime, 1)
    assert kp.inquiry_guard("询问老张", runtime, 2)
    assert kp.inquiry_guard("向周二打听老张", runtime, 1)


def test_destination_before_question():
    tools = {"kp_origin":"room_hall","kp_route":"move"}
    kp.restrict_route("从门厅前往地下室，询问怎么回门厅", bundle(), None, tools)
    assert tools["kp_targets"] == {"room_cellar"}
