"""Draft-only route editor, including a real isolated publish using synthetic input."""
from test_scenario_import_pipeline import FakeEmbedding, FakeManager, _fake_ai_requester
from trpg_server import scenario_import_ai as ai
from trpg_server.agents.narrative.store import load_bundle, build_index
from trpg_server.app_factory import create_app
from trpg_server.scenario_import_pipeline import ScenarioImportPipeline

def test_only_importer_can_review_nonpublic_routes(tmp_path,monkeypatch):
    monkeypatch.setattr(ai,"build_ai_requester",lambda:_fake_ai_requester)
    app=create_app(dict(TESTING=True,USER_MANAGER=FakeManager(),CONFIG_DIR=tmp_path/"config",
                KNOWLEDGE_BASES_DIR=tmp_path/"kb",ROOMS_DIR=tmp_path/"rooms",SCENARIOS_DIR=tmp_path/"scenarios",
                SCENARIO_IMPORTS_DIR=tmp_path/"imports",VECTOR_BACKEND="embedded",VECTOR_BACKEND_EXPLICIT=True,
                EMBEDDED_VECTOR_DB_PATH=tmp_path/"vectors",EMBEDDING_PROVIDER=FakeEmbedding()))
    store=app.extensions["scenario_import_store"]
    job=store.create(owner_id="1",filename="audit.md",metadata={"mode":"ai","title":"审校"})
    key=job["id"]
    source=store.root/key/"source"/"audit.md"
    source.parent.mkdir(exist_ok=True)
    source.write_text("# 大厅\n大厅里有一盏灯。\n\n# 作者吐槽\n这个本真难写。\n\n# 结局\n玩家离开大厅。",encoding="utf-8")
    with app.app_context():
        result=ScenarioImportPipeline(store,app.config).run(key)
    assert result["status"]=="done"
    script=job["script_id"]
    audit=f"/api/scripts/import/{key}/audit"
    publish=f"/api/scripts/{script}/publish"
    c=app.test_client()
    headers={"X-CSRF-Token":"csrf"}
    def login(uid):
        with c.session_transaction() as session:
            session.update(user_id=uid,username="tester",role="ADMIN",session_token="token",csrf_token="csrf")
    def send(edits):
        return c.post(publish,json={"jobId":key,"routeEdits":edits},headers=headers)
    login(2)
    assert c.get(audit).status_code==send({}).status_code==404
    login(1)
    response=c.get(audit)
    assert response.cache_control.no_store
    links=response.json["data"]["connections"]
    assert links and len(links["nodes"])==2
    edge,=links["links"]
    index,a,b,_,_=edge
    edits=dict(revision=links["revision"],remove=[index],add=[[a,b,"leads_to"]])
    for bad in [dict(revision="old"),dict(remove=[-1]),dict(remove=[True]),dict(remove=[]),
                dict(add=[[a,b,"portal"]]),dict(add=[[b,a,"leads_to"]]),dict(add=[[a,b,"adjacent"]]),
                dict(add=[[a,a,"adjacent"]]),dict(add=[[a,"missing","leads_to"]])]:
        assert send({**edits,**bad}).status_code==409
        assert store.get(key)["status"]=="done"
    assert c.post(publish,json={"jobId":key,"routeEdits":edits}).status_code==403
    before=store.load_intermediate(key,"narrative")
    sent=send(edits)
    assert sent.status_code==201,sent.json
    assert store.get(key)["status"]=="published" and send(edits).status_code==409
    assert store.load_intermediate(key,"narrative")==before
    n=load_bundle(tmp_path/"scenarios"/f"scenario-{script}",use_cache=False)
    link,=[e for e in n.edges if e.from_id==a and e.to_id==b]
    assert link.visibility=="kp_only" and not link.hard and not link.bidirectional
    assert b not in build_index(n).exits.get(a,[])
    assert c.get(audit).status_code==404
