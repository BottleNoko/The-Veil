"""Synthetic import guard tests. Never invoke a model or a live service."""
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from trpg_server.scenario_import_checks import correct_rooms, check_graph, verify_summary
from trpg_server.scenario_import_jobs import submit_import_job
from trpg_server.agents.narrative.opening import resolve_start_config, build_opening_pack
from trpg_server.agents.narrative.model import NarrativeBundle


def scene(name, kind="scene", text=""):
    return dict(id=name[:2], title=name, module_type=kind, summary="", content=name+"\n"+text,
                visibility="public")


def test_numbered_room_requires_evidence():
    rooms=[scene("R1：入口",text="通往大厅（区域R2）。另见 R3。"),scene("R2：天井"),
           scene("R3：宝库","item"),scene("R4：钢剑","item"),scene("L1：仓库","item")]
    correct_rooms(rooms)
    assert [x["module_type"] for x in rooms]==["scene","scene","scene","item","item"]
    graph=dict(start="R1",nodes=[dict(id=m["id"],kind="location") for m in rooms[:3]],
               edges=[{"from":"R1","to":"R3","type":"connect","source":"source_text",
                       "evidence":{"quote":"另见 R3。"}}])
    check_graph(rooms, graph)
    assert all(x["visibility"]=="kp_only" for x in rooms)
    assert [(e["from"],e["to"],e["visibility"]) for e in graph["edges"]]==[("R1","R2","kp_only")]
    assert rooms[0]["_check"]


def test_relationships_and_no_toc_paths():
    rooms=[scene("R1：入口"), scene("R2：大厅")]
    graph=dict(start="R1",nodes=[dict(id=key,kind="npc") for key in ["a","b"]],
               edges=[{"from":"a","to":"b","type":"friends","label":"旧友"}])
    check_graph(rooms,graph)
    edge,=graph["edges"]
    assert (edge["type"],edge["label"],edge["visibility"])==("relationship","旧友","kp_only")


def test_summary_dice():
    src="密室有 DC 12 陷阱，受到 3（1d6）伤害"
    m=scene("A1：门",text=src)
    m["summary"]="DC12 陷阱，3d6 伤害"
    verify_summary(m,m)
    assert "3（1d6）" in m["summary"] and src in m["content"]
    m["summary"]="DC17 陷阱，4d10"
    verify_summary(m,m)
    assert m["_check"] and "17" not in m["summary"] and "4d10" not in m["summary"]


def test_private_module_never_supplies_public_intro():
    bundle=NarrativeBundle.from_dict(dict(scenario_id="test",start={"location_id":"a"},
        meta={"source_routes_only":True},edges=[],nodes=[dict(id="a",kind="location",title="门厅",visibility="public")]))
    module=dict(id="intro",module_type="opening",content="凶手是园丁。",visibility="kp_only")
    scenario=dict(modules=[module])
    assert not resolve_start_config(bundle,scenario).get("public_intro")
    assert build_opening_pack(bundle,{},scenario)["public_intro"]==["你们抵达了门厅。"]
    module.update(visibility="public", content="风从门外吹来。")
    assert build_opening_pack(bundle,{},scenario)["public_intro"]==["风从门外吹来。"]


@pytest.mark.parametrize("mode,summary,publish",[
    (" AI ",{"issues":1},False),("ai",None,False),("ai",{"issues":0},True),("direct",{"issues":5},True)])
def test_auto_publish_requires_clear_audit(mode,summary,publish):
    store=Mock()
    store.get.return_value=dict(status="done",metadata=dict(mode=mode,autoPublish=True),
                             source_summary=summary,stage_meta=dict(progress=100))
    app=SimpleNamespace(config={},app_context=nullcontext,extensions={
        "scenario_import_executor": SimpleNamespace(submit=lambda fn: fn()), "scenario_import_store":store})
    with patch("trpg_server.scenario_import_pipeline.ScenarioImportPipeline.run"), \
         patch("trpg_server.scenario_import_publish.publish_import_job") as send:
        submit_import_job(app,"id")
    assert send.called==publish
    if not publish:
        note=store.update.call_args.kwargs["stage_meta"]
        assert note["progress"]==100 and "暂停" in note["auto_publish_error"]

