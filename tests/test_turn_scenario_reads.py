import json

from trpg_server.agents.context import AgentRequestContext
from trpg_server.agents.tools import room


def test_per_turn_reads_keep_live_scene_and_invalidate_on_rebind(monkeypatch, tmp_path):
    loads = []
    def load(path, sid, version):
        loads.append((sid, version))
        return {"id": sid, "modules": [
            {"id": f"module_{n}", "scene_id": str(n), "module_type": "scene",
             "title": "灯塔", "summary": "雨夜"*50, "content": "铜锁"+"锈"*4000}
            for n in range(49)]}
    monkeypatch.setattr(room, "_find_scenario", load)
    monkeypatch.setattr(room, "scenario_has_map_layer", lambda *args: False)
    def context():
        return AgentRequestContext(room_dir=tmp_path, scenarios_dir=tmp_path,
                                   tool_state={"_scenario_reads": {}})
    def update(scene, version):
        (tmp_path/"info.json").write_text(json.dumps(dict(
            scenario_id=12, scenario_version=version, active_scene_id=scene)))
    update("1", "v1")
    ctx = context()
    query = {"scene_id": "module_8", "query": "灯塔 虚构词", "module_type": "scene"}
    result = room.get_room_scenario_context(query, ctx)
    assert len(json.dumps(result, ensure_ascii=False)) < 4000
    assert result["matches"][0]["excerpt"].startswith("铜锁")
    assert result["matches"][0]["next_offset"] == 1400
    update("2", "v1")
    result = room.get_room_scenario_context({"scene_id": "8"}, ctx)
    assert result["active_scene_id"] == "2"
    page = room.get_room_scenario_module({"module_id":"module_8","module_type":"scene","offset":1400}, ctx)
    assert page["module"]["id"] == "module_8"
    assert page["module"]["next_offset"] == 4000
    assert loads == [(12, "v1")]
    update("2", "v2")
    room.get_room_scenario_context(query, ctx)
    room.get_room_scenario_context(query, context())
    assert loads == [(12,"v1"),(12,"v2"),(12,"v2")]


def test_ranked_keyword_lookup(monkeypatch, tmp_path):
    (tmp_path/"info.json").write_text('{"scenario_id":12}')
    monkeypatch.setattr(room, "_find_scenario", lambda *a: {"id":12, "modules":[
        {"id":"a","title":"灯塔","content":"风雨"},
        {"id":"b","title":"灯塔","content":"铜锁"}]})
    monkeypatch.setattr(room, "scenario_has_map_layer", lambda *a: False)
    ctx = AgentRequestContext(room_dir=tmp_path, scenarios_dir=tmp_path,
                              tool_state={"_scenario_reads":{}})
    result = room.get_room_scenario_context({"query":"灯塔 铜锁"},ctx)
    assert [m["id"] for m in result["matches"]] == ["b","a"]
    assert not room.get_room_scenario_context({"query":"雪山"},ctx)["matches"]
