import json
from dataclasses import replace

import pytest
import test_hint_guard as helper
from test_narrative_tools import _context
from trpg_server.agents import scene_travel as travel, kp_continuity as kp, turn_pipeline
from trpg_server.agents.context import AgentRequestContext
from trpg_server.agents.narrative.model import NarrativeBundle, NarrativeEdge, NarrativeNode
from trpg_server.agents.narrative.runtime import NarrativeRuntime
from trpg_server.agents.narrative.state_store import load_narrative_state, save_narrative_state, replay_narrative
from trpg_server.agents.narrative.store import save_bundle
from trpg_server.agents.tools.narrative import update_npc_state
from trpg_server.agents.profiles import AgentProfile
from trpg_server.agents.runtime import run_agent_completion, strip_tool_markup
from trpg_server.agents.tools.base import AgentTool, ToolRegistry


def graph():
    nodes = [NarrativeNode(id=k, title=t, kind="location") for k,t in [
        ("train","列车幻境：二战空袭与半转化体"), ("other","列车幻境：站台与石塔"),
        ("station","火车站"), ("pub","饮槟酒馆"), ("inn","安心客栈大堂"), ("later","安心客栈入住与金发少女")]]
    edges = [NarrativeEdge(id=x.id+"-next", type="adjacent", from_id=x.id, to_id=y.id, bidirectional=True)
             for x,y in zip(nodes, nodes[1:])]
    for key,name,home in [("gray","格雷","station"), ("kevin","凯文","inn")]:
        nodes.append(NarrativeNode(id=key, title=name, kind="npc"))
        edges.append(NarrativeEdge(id=key+"-home", type="inhabits", from_id=key, to_id=home))
    return NarrativeBundle(scenario_id="s1", nodes=nodes, edges=edges)


def actors():
    return [dict(user_id=i, character_card={"name":name}) for i,name in enumerate(["甲","乙","丙"],1)]


@pytest.fixture
def ctx(tmp_path):
    c = _context(tmp_path)
    c.user_id = 1
    c.tool_state = {}
    c.room_info = lambda: {"scenario_id":"s1","members":actors()}
    save_bundle(c.scenarios_dir/"s1", graph())
    save_narrative_state(c.room_dir, {"location":"train", "party_locations":{"甲":"train"}})
    return c


def test_split_follow_leave(ctx):
    travel.prepare_trip(ctx, "去客栈")
    runtime = NarrativeRuntime.load(ctx)
    assert runtime.location_id == "inn"
    assert runtime.narrative["party_locations"] == {"甲":"inn","2":"train","3":"train"}
    assert runtime.narrative["visit_log"] == ["inn"]
    assert "error" in update_npc_state({"npc":"格雷","follow_party":True},ctx)
    update_npc_state({"npc":"凯文","follow_party":True},ctx)
    ctx.tool_state = {}
    travel.prepare_trip(ctx, "去酒馆找格雷")
    runtime = NarrativeRuntime.load(ctx)
    assert runtime.location_id == "pub"
    replay = replay_narrative(ctx.room_dir)
    assert replay["party_locations"] == runtime.narrative["party_locations"]
    assert replay["npc_state"]["kevin"]["location"] == "pub"
    assert replay["npc_state"]["kevin"]["following"] == "甲"
    assert not kp.inquiry_guard("问凯文小镇的历史", runtime, 1)
    assert kp.inquiry_guard("问格雷", runtime, 1)
    update_npc_state({"npc":"凯文","visible":False},ctx)
    assert kp.inquiry_guard("问凯文小镇的历史", NarrativeRuntime.load(ctx), 1)
    ctx.user_id, ctx.tool_state = 2, {}
    travel.prepare_trip(ctx, "去客栈")
    assert NarrativeRuntime.load(ctx).narrative["party_locations"] == {"甲":"pub","2":"inn","3":"train"}
    ctx.user_id, ctx.tool_state = 1, {}
    travel.prepare_trip(ctx,"检查门口")
    assert NarrativeRuntime.load(ctx).location_id == "pub"
    update_npc_state({"npc":"凯文","location":"inn","visible":True},ctx)
    assert kp.inquiry_guard("问凯文小镇的历史", NarrativeRuntime.load(ctx), 1)


@pytest.mark.parametrize("change", [dict(hard=True),dict(condition={"clue":"key"}),dict(visibility="hidden"),dict(bidirectional=False)])
def test_protected_path(ctx, change):
    b = graph()
    b.edges[1] = replace(b.edges[1], **change)
    save_bundle(ctx.scenarios_dir/"s1", b)
    travel.prepare_trip(ctx,"去酒馆找格雷")
    assert "travel_block" in ctx.tool_state
    ctx.tool_state = {}
    travel.prepare_trip(ctx,"去酒馆找格雷")
    assert "重新核对" in ctx.tool_state["travel_block"]
    assert load_narrative_state(ctx.room_dir)["location"] == "train"


@pytest.mark.parametrize("text", ["问凯文怎么去客栈","如果去客栈","去酒馆吗？","不去酒馆","我先搜查再去客栈","打电话问格雷"])
def test_no_move(ctx,text):
    travel.prepare_trip(ctx,text)
    assert load_narrative_state(ctx.room_dir)["location"] == "train"


def test_http(tmp_path, monkeypatch):
    helper._write_room(tmp_path, suggestions_enabled=False)
    directory = tmp_path/"rooms/r-1"
    info = json.loads((directory/"info.json").read_text())
    info.update(room_mode="scripted",scenario_id="s1",scenario_binding="required",active_scene_id="train")
    info["members"][0]["character_card"] = {"name":"甲"}
    (directory/"info.json").write_text(json.dumps(info))
    scene = tmp_path/"scenarios/s1"
    scene.mkdir(parents=True)
    (scene/"scenario.json").write_text('{"id":"s1","modules":[]}')
    save_bundle(scene, graph())
    save_narrative_state(directory, {"location":"train","clock":{"turn":3}})
    client = helper._app(tmp_path).test_client()
    helper._login(client)
    helper._stub_pipeline(monkeypatch, "柜台上有一本登记簿。")
    monkeypatch.setattr(turn_pipeline, "prepare_voice", lambda *a, **kw: {})
    def send(text):
        r = client.post("/api/chat",json={"room_id":"r-1","content":text},headers={"X-CSRF-Token":"csrf"})
        assert r.status_code == 200, r.json
        return r.json["content"]
    assert "登记簿" in send("去客栈")
    assert load_narrative_state(directory)["location"] == "inn"
    send("去客栈")
    assert load_narrative_state(directory)["visit_log"] == ["inn"]
    helper._stub_pipeline(monkeypatch, "【NPC:格雷】我在这里。")
    assert "我在这里" not in send("去酒馆找格雷")
    assert load_narrative_state(directory)["location"] == "pub"
    assert "没有看到" in send("问凯文小镇的历史")
    assert "原处" in send("去码头")
    assert "重新核对" in send("去码头")
    helper._stub_pipeline(monkeypatch, "你们又回到了列车幻境，四周都是迷雾。")
    answer = send("去客栈")
    assert "安心客栈" in answer and "幻境" not in answer
    monkeypatch.setattr(turn_pipeline, "run_agent_completion",
                        lambda **kw: turn_pipeline.AgentCompletionResult(error="timeout"))
    answer = send("去酒馆")
    assert "酒馆" in answer and "中断" in answer
    before = load_narrative_state(directory)["visit_log"]
    helper._stub_pipeline(monkeypatch, "柜台空着。")
    send("去酒馆")
    assert load_narrative_state(directory)["visit_log"] == before
    assert load_narrative_state(directory)["location"] == "pub"


def test_xml():
    xml = "<tool_call>\n<function=room_get_scenario_module>\n<parameter=module_id>module_020</parameter></function></tool_call>"
    assert strip_tool_markup("灯亮了。"+xml+"门开了。") == "灯亮了。门开了。"
    assert strip_tool_markup("灯亮了。"+xml[:35]) == "灯亮了。"
    replies = iter([xml, "门开了。"])
    tool = AgentTool(name="test.echo", description="Echo",parameters={"type":"object","properties":{}},
                     handler=lambda *args: pytest.fail("must not execute pasted calls"))
    result = run_agent_completion(
        requester=lambda payload: {"choices":[{"message":{"role":"assistant","content":next(replies)}}]},
        base_payload={"model":"fake","messages":[{"role":"user","content":"查看"}]},
        profile=AgentProfile(id="kp",name="KP",prompt="prompt",tool_names=["test.echo"]),
        registry=ToolRegistry([tool]), context=AgentRequestContext(room_id="r"))
    assert result.content == "门开了。"


def test_joint_authority(ctx):
    from flask import Flask
    from trpg_server.room_ops import joint_turns
    app = Flask(__name__)
    group = [dict(uid="1",id="a",place="place:客栈",content="去客栈"),
             dict(uid="2",id="b",place="@follow",content="我跟甲一起")]
    with app.app_context():
        app.extensions["joint_turns"] = {(ctx.room_id,"a"):dict(end=joint_turns.monotonic(), owners={"inn":"a"},
                                                               groups={"inn":group})}
        assert not joint_turns.claim_group(ctx.room_id,2,["a","b"])
        assert not joint_turns.claim_group(ctx.room_id,1,["a","c"])
        travel.prepare_trip(ctx, "【联合行动】去酒馆", ["a","b"])
        assert load_narrative_state(ctx.room_dir)["party_locations"] == {"甲":"inn","2":"inn","3":"train"}
        assert not joint_turns.claim_group(ctx.room_id,1,["a","b"])
        ctx.tool_state = {}
        travel.prepare_trip(ctx,"【联合行动】去酒馆", ["a","b"])
        assert "过期" in ctx.tool_state["travel_block"]


def test_manual_and_map(ctx, monkeypatch):
    b = graph()
    save_bundle(ctx.scenarios_dir/"s1", replace(b,topology_source="manual"))
    travel.prepare_trip(ctx,"去客栈")
    assert load_narrative_state(ctx.room_dir)["location"] == "train"
    save_bundle(ctx.scenarios_dir/"s1", b)
    monkeypatch.setattr(NarrativeRuntime,"map_layer_available",lambda self: True)
    travel.prepare_trip(ctx,"去客栈")
    assert load_narrative_state(ctx.room_dir)["location"] == "train"


def test_trigger(ctx):
    b = replace(graph(), triggers=[{"id":"door","binding":{"kind":"enter","location_id":"station"}}])
    save_bundle(ctx.scenarios_dir/"s1", b)
    travel.prepare_trip(ctx,"去客栈")
    assert load_narrative_state(ctx.room_dir)["location"] == "train"
