"""Original fixtures for cross-chapter imports. No network or model."""
import pytest

from trpg_server import scenario_import_ai as ai
from trpg_server.scenario_audit import save_audit
from trpg_server.scenario_documents import parse_scenario_document
from trpg_server.scenario_import_jobs import ImportJobStore
from trpg_server.scenario_import_checks import check_graph, correct_rooms


def chapter(mid, name, line, body="", kind="scene"):
    return dict(id=mid,title=name,summary="",module_type=kind,content=name+("\n"+body if body else ""),
                start_line=line,end_line=line+body.count("\n")+bool(body),visibility="kp_only")


def analyze(modules, parts=None):
    correct_rooms(modules)
    graph=ai._merge_block_graph(parts or [],modules)
    check_graph(modules,graph)
    return graph


def audit(tmp_path, text, modules, graph, exclusions=None):
    store=ImportJobStore(tmp_path)
    job=store.create(owner_id="a",filename="x.txt",metadata={})["id"]
    doc=parse_scenario_document(text.encode(),"x.txt")
    save_audit(store,job,doc,dict(modules=modules,narrative=graph,exclusions=exclusions))
    return store.load_intermediate(job,"source_audit")


@pytest.mark.parametrize("line", [
    "门不通往Ｒ２。","通往Ｒ２的石门已封死。","若持有钥匙，可以通往Ｒ２。","据说通往Ｒ２。",
    "通往Ｒ２？","暗门通往Ｒ２，尚未开启。","翻阅资料可知，这里曾通往Ｒ２，现已坍塌。",
    "Door leads to R2 only if the bell rings.", "通往Ｒ２０。","请参阅 R2。"])
def test_truncated_ai_quote_is_not_proof(line):
    modules=[chapter("a","Ｒ１：门厅",1,line),chapter("b","（Ｒ２）图书室",3)]
    g=analyze(modules,[dict(edges=[{"from":"a","to":"b","type":"connected-to",
          "evidence":{"quote":"通往Ｒ２"},"visibility":"public"}])])
    assert not g["edges"] and modules[0]["_check"]
    assert modules[0]["content"].endswith(line)


def test_numbered_named_and_ending_routes(tmp_path):
    modules=[chapter("a","Ｒ１：门厅",1,"东门直通区域 Ｒ２。侧门通往书房。"),
             chapter("b","（Ｒ２）图书室",3,"木梯通往书房。"),
             chapter("c","书房",5,"触发结局一：归途。"),
             chapter("d","结局一：归途",7,"平安离开。","background")]
    text="\n".join(m["content"] for m in modules)
    g=analyze(modules)
    assert g["nodes"][-1]["kind"]=="ending"
    assert {(e["from"],e["to"]) for e in g["edges"]}=={("a","b"),("a","c"),("b","c"),("c","d")}
    assert all(not e["hard"] and e["visibility"]=="kp_only" and e["evidence"]["quote"] in text for e in g["edges"])
    detail=audit(tmp_path,text,modules,g)
    assert detail["fixes"][0]["start"]==7
    links=[i for i in detail["sections"] if i.get("category")=="通道"]
    assert [i["start"] for i in links]==[2,2,4,6]


def test_blocked_routes_retain_real_line_after_exclusion(tmp_path):
    modules=[chapter("a","入口",1,"通往书房的门已上锁。\n通往仓库。"),chapter("b","书房",4),
             chapter("c","仓库",5),chapter("d","仓库",6)]
    g=analyze(modules)
    assert not g["edges"]
    result=audit(tmp_path,"标题页\n入口\n通往书房的门已上锁。\n通往仓库。\n书房\n仓库\n仓库",
                 modules,g,[dict(line_start=1,line_end=1)])
    assert [i["start"] for i in result["issues"] if i.get("category")=="通道"]==[3,4]
    assert "_questions" not in modules[0]


def test_refuse_unverified_ending_and_inference():
    m=[chapter("a","结局说明",1),chapter("b","结局一",2)]
    m[1]["content"]="如何决定结局一"
    g=analyze(m,[dict(edges=[{"from":"a","to":"b","type":"next","label":"按章节顺序推定"}])])
    assert all(n["kind"]=="location" for n in g["nodes"]) and not g["edges"]


def test_local_ids_namesakes_aliases_and_unresolved_links(tmp_path):
    modules=[chapter("a","花园",1,"林又名小林。林和苏是旧友。"),chapter("b","渡口",3,"林在船上。"),
             chapter("c","街道",5)]
    one=dict(start=1,end=2,modules=[dict(id="r",title="花园")],
             nodes=[dict(id="n",kind="npc",title="林",aliases=["小林","虚构称呼"],location="r"),
                    dict(id="s",kind="npc",title="苏",location="r")],
             edges=[{"from":"小林","to":"s","type":"relationship","label":"旧友","evidence":{"quote":"林和苏是旧友。"}},
                    {"from":"虚构称呼","to":"n","type":"relationship"}])
    two=dict(start=3,end=4,modules=[dict(id="r",title="渡口")],
             nodes=[dict(id="n",kind="npc",title="林",location="r")])
    three=dict(start=5,end=5,edges=[{"from":"林","to":"c","type":"inhabits"},{"from":"n","to":"c","type":"inhabits"}])
    g=analyze(modules,[one,two,three])
    people=[n for n in g["nodes"] if n["title"]=="林"]
    assert len(people)==2 and {n["location"] for n in people}=={"a","b"}
    assert not any(e["to"]=="c" for e in g["edges"])
    r,=[e for e in g["edges"] if e["type"]=="relationship"]
    assert r["from"]=="n" and r["to"]=="s" and r["visibility"]=="kp_only"
    detail=audit(tmp_path,"\n".join(m["content"] for m in modules),modules,g)
    assert any(i["start"]==2 and i.get("category")=="人物关系" for i in detail["sections"])
    assert {i["start"] for i in detail["issues"]}=={1,3,5}


def test_detail_collision_never_reassigns_an_unrelated_npc():
    g=dict(nodes=[dict(id="a",kind="location",title="桥"),dict(id="b",kind="location",title="钟楼"),
                  dict(id="n",kind="npc",title="门卫",location="a")],edges=[])
    ai._absorb_graph(g,dict(nodes=[dict(id="n",kind="npc",title="门卫",location="b")],
                       edges=[{"from":"n","to":"b","type":"inhabits"}]))
    assert len(g["nodes"])==4 and g["edges"][0]["from"]==g["nodes"][-1]["id"]!="n"
