import json
from threading import Event, Thread

import pytest
from flask import Flask, session

from trpg_server.agents import fish
from trpg_server.turn_resume import run_once


def test_failover_continues_after_tool_without_restarting(monkeypatch):
    monkeypatch.setattr(fish,"_retry_at",0)
    calls=[]
    def local(data):
        calls.append("local")
        if len(calls)==1:
            return {"tool": "roll"}
        raise RuntimeError("HTTP 400: an illegal memory access was encountered")
    backup={"agent_requester": lambda payload: payload, "model":"deepseek-flash"}
    request=fish.FishRequester(local,backup,lambda: calls.append("switched"))
    assert request({})["tool"]=="roll"
    messages=[{"role":"tool","content":"rolled 51"}]
    payload={"messages":messages,"metadata":{"x":1},"model":"local"}
    result=request(payload)
    assert result["messages"]==messages and "metadata" not in result
    assert result["model"]=="deepseek-flash" and payload["model"]=="local"
    request(payload)
    assert calls==["local","local","switched"]
    assert fish.FishRequester(local,backup,lambda:None)(payload)["model"]=="deepseek-flash"
    monkeypatch.setattr(fish,"_retry_at",0)
    assert fish.FishRequester(lambda p: "ready",backup,lambda:None)(payload)=="ready"


def test_no_unapproved_target_or_retry_on_input_error(monkeypatch):
    monkeypatch.setattr(fish,"_retry_at",0)
    def config(url, key):
        return {"config":{"api_key":key,"base_url":url},"models":[{"id":"deepseek-flash"}]}
    assert not fish.backup_target([("x",config("https://invalid.local","fake"))])
    assert not fish.backup_target([("x",config("https://api.deepseek.com",""))])
    assert fish.backup_target([("x",config("https://api.deepseek.com/v1","fake"))])[0]=="x"
    def fail(data):
        raise RuntimeError("HTTP 400 invalid context")
    with pytest.raises(RuntimeError):
        fish.FishRequester(fail,{"model":"deepseek-flash"},lambda:None)({})


def test_turn_reconnect_is_session_scoped_and_never_reexecutes(tmp_path):
    app=Flask(__name__)
    app.secret_key="test"
    app.config["ROOMS_DIR"]=tmp_path
    room=tmp_path/"room"
    room.mkdir()
    info=room/"info.json"
    info.write_text(json.dumps({"id":"room","members":[{"user_id":1}]}))
    started,finish=Event(),Event()
    calls=[]
    def generate():
        calls.append(1)
        started.set()
        assert finish.wait(5)
        return {"content":"ok"}
    def run(resume=True, token="original"):
        with app.test_request_context("/api/chat"):
            session.update(user_id=1,session_token=token,role="USER")
            result=run_once(dict(room_id="room",ai_request_id="id",resume_only=resume),generate)
            return app.make_response(result)
    thread=Thread(target=run,args=(False,))
    thread.start()
    try:
        assert started.wait(3)
        assert run().status_code==202
        assert run(False).status_code==202
        assert run(token="another").status_code==410
    finally:
        finish.set()
        thread.join()
    assert run().json=={"content":"ok"}
    info.write_text(json.dumps({"id":"room","members":[]}))
    assert run().status_code==403
    assert calls==[1]


def test_warmup_only_when_loaded_and_idle(monkeypatch):
    from types import SimpleNamespace
    sent=[]
    models=[]
    busy=[]
    monkeypatch.setattr(fish.requests, "get", lambda *args,**kw: SimpleNamespace(json=lambda:{"data":models}))
    monkeypatch.setattr(fish.requests, "post", lambda url,**kw: sent.append(kw["json"]) or SimpleNamespace(status_code=200))
    monkeypatch.setattr(fish, "snapshot",lambda:busy)
    fish._probe()
    models.append({"id":fish.MODEL, "status":{"value":"loaded"}})
    busy.append({"provider":"lmstudio","in_flight":1})
    fish._probe()
    assert not sent
    busy.clear()
    fish._probe()
    assert len(sent)==1 and sent[0]["max_tokens"]==1
