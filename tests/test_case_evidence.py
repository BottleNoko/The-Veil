import importlib.util
import json
from pathlib import Path

import pytest
from flask import Flask

from test_chat_turn_pipeline import _login, _write_room
from test_narrative_tools import _bundle
from test_props import _letter_spec
from trpg_server.agents.case_record import CaseRecord, observations, time_change
from trpg_server.agents.narrative.ledger import load_facts, read_ledger_events
from trpg_server.agents.narrative.model import NarrativeNode
from trpg_server.agents.narrative.runtime import NarrativeRuntime
from trpg_server.agents.narrative.state_store import load_narrative_state, replay_narrative, save_narrative_state
from trpg_server.props import store


def test_tagged_testimony_is_not_the_current_story_clock_or_another_witness():
    prose = "【NPC:陈文】我在家过了一夜。次日清晨，半小时后我就走了。我父亲今年七十岁。【旁白】现在是下午。"
    assert time_change({"story_day": 2, "in_game_time": "中午"}, prose) == {"in_game_time": "下午"}
    assert list(observations(prose, "张静")) == []
    assert list(observations(prose, "陈文")) == [("陈文的父亲", "年龄", "70")]
    for line in ("“我父亲是个医生。”", "“我父亲也许六十五岁。”", "“我父亲六十三岁？”"):
        assert list(observations(line, "陈文")) == []
    assert list(observations("“我父亲六十三岁。”")) == []
from trpg_server.agents.narrative.store import save_bundle


@pytest.fixture
def case(tmp_path):
    _write_room(tmp_path)
    folder = tmp_path/"rooms/r-1"
    info = json.loads((folder/"info.json").read_text())
    info["scenario_id"] = "s1"
    info["members"][0]["character_card"] = dict(id="c1",name="小江")
    second = dict(user_id=2,username="other",is_active=True,status="active",
                  character_card={"id":"c2","name":"小李"})
    info["members"] = [info["members"][0], second]
    (folder/"info.json").write_text(json.dumps(info))
    graph = _bundle()
    graph.nodes.extend(NarrativeNode(kind="clue", id=k, title=title, summary="摘要"+title, visibility=visibility,
                                    reveal_when={"flag":"found"} if k == "b" else {})
                       for k,title,visibility in [("a","公开现场","public"),("b","只给小江","hidden"),
                                                  ("c","幕后身份","kp_only"),("d","未发现","hidden")])
    path = tmp_path/"scenarios/s1"
    path.mkdir(parents=True,exist_ok=True)
    (path/"scenario.json").write_text('{"id":"s1","modules":[]}')
    save_bundle(path,graph)
    state = {"location":"room_hall","party_locations":{"1":"room_hall","2":"room_cellar"},
             "party_split":True,"flags":{"found":True},"revealed_clues":["a","b","c"],"pc_known_clues":{"1":["b"]}}
    save_narrative_state(folder,state)
    return NarrativeRuntime(graph,state,None,room_dir=folder,room_info=info)


def test_handbook_rechecks_ownership_and_redaction_on_every_read(tmp_path, case):
    app=Flask(__name__)
    app.config.update(TESTING=True,SECRET_KEY="test",ROOMS_DIR=tmp_path/"rooms",SCENARIOS_DIR=tmp_path/"scenarios",
                      CHARACTERS_DIR=tmp_path/"cards",HISTORY_DIR=tmp_path/"history",CONFIG_DIR=tmp_path/"config")
    path=Path(__file__).resolve().parents[1]/"data/plugins/investigator-book/entry.py"
    spec=importlib.util.spec_from_file_location("case_book",path)
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    app.register_blueprint(mod.bp)
    test=app.test_client()
    private=_letter_spec(room_id="r-1",title="个人资料",visibility={"mode":"partial","revealed_to":[1]},
                         fields={"body":"秘钥密码已划去"},redaction=[{"field":"body","start":0,"end":4}])
    store.write_prop(case.room_dir,private)
    store.write_prop(case.room_dir,_letter_spec(room_id="r-1",title="隐秘内容"))
    def fetch(n):
        _login(test,n)
        response=test.get(f"/api/plugins/investigator-book/book/r-1?card=c{n}",headers={"X-Book-User":str(n)})
        assert response.status_code==200
        assert "no-store" in response.headers["Cache-Control"]
        assert not response.json["doc"]["clues"]
        assert all(s not in response.get_data(as_text=True) for s in ("隐秘内容","秘钥密码","幕后身份","未发现"))
        return response.json
    first=fetch(1)
    assert [x["ref"] for x in first["discoveries"]]==["公开现场","只给小江"]
    assert first["handouts"][0]["ref"]=="个人资料"
    assert "秘钥密码" not in first["handouts"][0]["text"] and "已划去" in first["handouts"][0]["text"]
    other=fetch(2)
    assert not other["handouts"]
    assert [x["ref"] for x in other["discoveries"]]==["公开现场"]
    store.update_prop(case.room_dir,private["id"],lambda old:{**old,"visibility":{"mode":"hidden"}})
    assert not fetch(1)["handouts"]


def test_private_cards_do_not_enter_shared_prompt_or_fact_store(case):
    specs=[_letter_spec(title="绝密名单",fields={"body":"四起失踪"},visibility={"mode":"partial","revealed_to":[1]}),
           _letter_spec(title="未发现",fields={"body":"六起命案"}),
           _letter_spec(title="公开电报",fields={"body":"四起命案、三起失踪。七人遇害。"},
                        visibility={"mode":"revealed"},redaction=[{"field":"body","start":10,"end":14}])]
    owner=CaseRecord(case,1,specs)
    other=CaseRecord(case,2,specs)
    assert owner.personal_count==1 and other.personal_count==0
    for obj in (owner,other):
        text=obj.guidance()
        assert "绝密名单" not in text and "未发现" not in text and "公开电报" in text
        assert "失踪案件 3" in text and "失踪案件 4" not in text and "死亡人数 7" not in text
        assert "待核" in obj.review("报纸上有五起失踪。") or "还需核实" in obj.review("报纸上有五起失踪。")
        assert obj.review("门上有五张寻人启事。")=="门上有五张寻人启事。"
    owner.commit("调查公报","墙上有五张寻人启事。","test-a")
    assert len(load_facts(case.room_dir))==1
    assert "绝密" not in json.dumps(load_facts(case.room_dir),ensure_ascii=False)


def test_replay_idempotency_and_separate_player_locations(case):
    case.narrative["location"]="room_cellar"
    for _ in range(2):
        CaseRecord(case,2).commit("看挂钟","时钟指向午后。十分钟后，门开了。镇上有三人失踪。","same")
    state=load_narrative_state(case.room_dir)
    assert state["clock"]["turn"]==1 and state["clock"]["story_minutes"]==10
    assert state["clock"]["in_game_time"]=="午后"
    assert state["location"]=="room_hall" and state["party_locations"]["2"]=="room_cellar"
    assert len(read_ledger_events(case.room_dir))==1
    assert replay_narrative(case.room_dir)["clock"]==state["clock"]
    assert len(load_facts(case.room_dir))==1
    assert "失踪人数 3" in CaseRecord(case,2).guidance()
    case.room_info["dialogue_epoch"]="next"
    assert "失踪人数 3" not in CaseRecord(case,2).guidance()


def test_witness_numbers_and_time_require_explicit_evidence():
    assert list(observations("有四个人失踪吗？可能有五人失踪。"))==[]
    assert ("案件","失踪人数","24") in list(observations("二十四人失踪。"))
    assert ("刘易斯","年龄","63") in list(observations("刘易斯现年六十三岁。"))
    assert not time_change({"in_game_time":"晚上"},"他低声说：“第二天上午，我才知道。”")
    assert not time_change({"in_game_time":"晚上"},"挂钟指向午后。")
    assert time_change({"in_game_time":"晚上"},"次日清晨，车站开门。")==dict(in_game_time="清晨",story_day=2)
