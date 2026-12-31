from flask import Flask
import pytest
from trpg_server import scenario_import_ai as ai, scenario_ai
from trpg_server.scenario_documents import fitz, parse_scenario_document
from trpg_server.scenario_audit import save_audit
from trpg_server.scenario_import_jobs import ImportJobStore
from trpg_server.routes.scenario_imports import bp


def test_tail_and_retry(monkeypatch):
    assert ai._split_blocks(["x"*10001]*65)[-1][1]==65
    monkeypatch.setattr(ai, "_split_blocks", lambda lines:[(1,1),(2,2)])
    cache={}
    cp=ai.Checkpoint(cache.get,cache.__setitem__)
    calls=[]
    def request(*args, **kwargs):
        i=args[1]
        calls.append(i)
        if i==2 and calls.count(2)==1:
            return None
        return {"nodes":[dict(id="npc",kind="npc",title="甲")],"modules":[dict(title=str(i),start_line=i,end_line=i,module_type="scene")]}
    monkeypatch.setattr(ai, "_block_prompt", lambda title,lines,a,b,*args:a)
    monkeypatch.setattr(ai, "_request_json",request)
    def run():
        return ai.analyze_blocks("A\nB","T",None,ai.AnalysisReport(),checkpoint=cp)
    with pytest.raises(ai.GraphGenerationError):
        run()
    modules,_=run()
    assert calls.count(1)==1 and calls.count(2)==2 and len(modules)==2


def test_cross_block():
    graph=ai._merge_block_graph([
        dict(start=i,end=i,modules=[dict(title="房间",id="room")],
             nodes=[dict(title=f"NPC{i}",kind="npc",id="npc_1",location="room")])
        for i in (1,2)], [dict(start_line=i,title="房间",id=f"m{i}",module_type="scene",summary="") for i in (1,2)])
    npc={n["title"]:n["id"] for n in graph["nodes"] if n["kind"]=="npc"}
    assert len(set(npc.values()))==2
    assert all(any(e["from"]==npc[f"NPC{i}"] and e["to"]==f"m{i}" for e in graph["edges"]) for i in (1,2))


def test_check(tmp_path):
    raw="序\n目录\n力量 45 HP: 10\n尾"
    parsed=parse_scenario_document(raw.encode(),"x.txt")
    m=ai._normalize_modules(dict(modules=[dict(title="甲",start_line=2,end_line=2,module_type="npc",
        attributes=dict(STR=45,DEX=45),battle=dict(hp=1),weapons=[dict(name="刀")])]),
        ["序","力量 45 HP: 10","尾"],ai.AnalysisReport())[0]
    assert m["attributes"]==dict(STR=45) and not m["battle"] and not m["weapons"]
    store=ImportJobStore(tmp_path)
    job=store.create(owner_id="a",filename="x.txt",metadata={})["id"]
    save_audit(store,job,parsed,dict(modules=[m],exclusions=[dict(line_start=2,line_end=2)]))
    audit=store.load_intermediate(job,"source_audit")
    assert {i["start"] for i in audit["issues"]}=={1,2,3,4}
    assert "_check" not in m


@pytest.mark.parametrize("url",["https://api.deepseek.com.other.invalid","http://api.deepseek.com","https://else.invalid"])
def test_no_fallback(monkeypatch,url):
    monkeypatch.setattr(scenario_ai,"load_enabled_platforms",lambda *a:[("deepseek",dict(config=dict(base_url=url,api_key="fake")))])
    with Flask(__name__).app_context(), pytest.raises(RuntimeError,match="DeepSeek"):
        ai.build_ai_requester()


def test_pdf_owner(tmp_path):
    pdf=fitz.open()
    page=pdf.new_page()
    for x,y,t in [(30,50,"LEFT"),(320,50,"RIGHT"),(30,150,"BOTTOM"),(320,150,"OTHER")]:
        page.insert_text((x,y),t*4)
    pdf.new_page()
    raw=pdf.tobytes()
    class OCR:
        def extract(self,raw): return [{"text":"scanned text"}]
    doc=parse_scenario_document(raw,"x.pdf",ocr_provider=OCR())
    assert "scanned" in doc.markdown and doc.page_audit[0]["columns"]
    assert doc.markdown.index("BOTTOM")<doc.markdown.index("RIGHT")
    store=ImportJobStore(tmp_path)
    job=store.create(owner_id="a",filename="x.pdf",metadata={})["id"]
    source=tmp_path/job/"source"
    source.mkdir(exist_ok=True)
    (source/"x.pdf").write_bytes(raw)
    store.save_intermediate(job,"parsed",{"markdown":doc.markdown})
    save_audit(store,job,doc)
    store.update(job,status="done")
    app=Flask(__name__)
    app.secret_key="test"
    app.extensions["scenario_import_store"]=store
    app.register_blueprint(bp)
    client=app.test_client()
    url="/api/scripts/import/"+job+"/audit"
    assert client.get(url).status_code==401
    with client.session_transaction() as sess: sess["user_id"]="b"
    assert client.get(url).status_code==client.get(url+"/page/1").status_code==404
    with client.session_transaction() as sess: sess["user_id"]="a"
    assert client.get(url).json["data"]["text"]==doc.markdown
    assert client.get(url+"/page/3").status_code==404
    resp=client.get(url+"/page/1")
    assert resp.data.startswith(b"\x89PNG") and "no-store" in resp.headers["Cache-Control"]


def test_deepseek_only(monkeypatch):
    import requests
    from trpg_server import ai_platform_resolver, role_config
    platforms=[("other",dict(config=dict(base_url="https://other.invalid",api_key="test"))),
               ("deepseek",dict(config=dict(base_url="https://api.deepseek.com/v1",api_key="test")))]
    monkeypatch.setattr(scenario_ai,"load_enabled_platforms",lambda *args:platforms)
    monkeypatch.setattr(scenario_ai,"select_model",lambda cfg:"deepseek-chat")
    monkeypatch.setattr(role_config,"resolve_task_model",lambda *args:"deepseek-v4-pro")
    monkeypatch.setattr(ai_platform_resolver,"mark_platform_success",lambda *args,**kw:None)
    seen=[]
    def post(url,**kwargs):
        assert kwargs["json"]["model"]=="deepseek-flash"
        seen.append((url,kwargs["allow_redirects"]))
        resp=requests.Response()
        resp.status_code=200
        resp._content=b'{"choices":[{"message":{"content":"OK"}}]}'
        return resp
    monkeypatch.setattr(requests,"post",post)
    with Flask(__name__).app_context():
        assert ai.build_ai_requester()("test")=="OK"
    assert seen==[("https://api.deepseek.com/v1/chat/completions",False)]

def test_supplement_opt_in(monkeypatch):
    import requests
    from trpg_server.scenario_import_pipeline import vision_callback_for
    assert vision_callback_for({},{"vision":"on"}) is None
    assert vision_callback_for({},{"vision":"off","deepseek_images":True}) is None
    monkeypatch.setattr(scenario_ai,"load_enabled_platforms",lambda *a:[("deepseek",dict(config=dict(base_url="https://api.deepseek.com",api_key="fake")))])
    seen=[]
    def post(url,**kw):
        seen.append(kw)
        resp=requests.Response()
        resp.status_code=200
        resp._content=b'{"choices":[{"message":{"content":"image"}}]}'
        return resp
    monkeypatch.setattr(requests,"post",post)
    out=vision_callback_for({},{"deepseek_images":True})(b"abc","image/png")
    assert out["text"]=="image"
    assert seen[0]["json"]["model"]=="deepseek-flash" and not seen[0]["allow_redirects"]


def test_no_private_exits():
    from trpg_server.agents.narrative.model import NarrativeBundle
    from trpg_server.agents.narrative.store import build_index
    from trpg_server.scenario_audit import restrict_exits
    b=NarrativeBundle.from_dict(dict(nodes=[dict(id="a",title="A",kind="location",visibility="public"),
        dict(id="b",title="B",kind="location",visibility="kp_only")],
        edges=[{"from":"a","to":"b","type":"adjacent","visibility":"public","bidirectional":True}]))
    restrict_exits(b)
    assert b.edges[0].visibility=="kp_only"
    assert build_index(b).exits=={"a":[]}
