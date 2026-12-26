import json
import pytest
import test_hint_guard as helper
from test_chat_turn_pipeline import _write_room, _app, _login
from trpg_server.agents import turn_pipeline as pipeline
from trpg_server.agents.kp_identity import TurnIdentity, declaration
from trpg_server.routes.chat_helpers import _compact_history_with_ai


def members():
    return [dict(user_id=i, username=username, is_active=True, status="active", role="USER",
                 character_card=dict(name=name,id=str(i),equipment=items))
            for i,username,name,items in [(1,"tester","韩川",[dict(name="黑色皮手套")]),(2,"user2","李白",[])]]


def who(uid):
    return dict(user_id=uid, character_name=members()[uid-1]["character_card"]["name"])


def test_http_distinct_players(tmp_path, monkeypatch):
    _write_room(tmp_path)
    path = tmp_path/"rooms/r-1/info.json"
    info = json.loads(path.read_text())
    info["members"] = members()
    info["members"][0].update(role="ADMIN",room_role="owner")
    path.write_text(json.dumps(info))
    app = _app(tmp_path)
    clients = [app.test_client(), app.test_client()]
    _login(clients[0])
    _login(clients[1],2,"user2","USER")
    helper._stub_pipeline(monkeypatch,"")
    calls = []
    responses = iter(["你戴好手套。","你戴着手套摸了门把手。","你站在窗边。","你站在桌旁。"])
    def answer(**kw):
        calls.append(kw["base_payload"]["messages"])
        return pipeline.AgentCompletionResult(content=next(responses))
    monkeypatch.setattr(pipeline,"run_agent_completion",answer)
    spoken = []
    monkeypatch.setattr(pipeline,"prepare_voice",lambda text, **kw: spoken.append(text) or {})
    def send(idx,text):
        response = clients[idx].post("/api/chat",json=dict(room_id="r-1",content=text,user_id=1),
                                     headers={"X-CSRF-Token":"csrf"})
        assert response.status_code == 200, response.json
        return response.json["content"]
    send(0,"我戴上黑色皮手套")
    result = send(1,"我看看手套")
    assert "摸了门把手" not in result and result == spoken[-1]
    history = "\n".join(x["content"] for x in calls[-1])
    assert "[speaker=tester; character=韩川]" in history
    assert "[KP 回复 韩川]" in history
    assert "[speaker=user2; character=李白]" in calls[-1][-1]["content"]
    assert '"此前声明穿戴": ["手套"]' in history
    assert "窗边" in send(0,"看看周围")
    assert "桌旁" in send(1,"看看周围")


@pytest.mark.parametrize("text",["手套是谁的","我问他戴了手套吗","我没有戴手套","如果我戴上手套","我看他戴着手套","我戴手套了吗","我戴上手套了吗","我戴着手套的同伴"])
def test_mentions(text):
    assert not declaration(text)


def test_identity_compaction_transfer_and_removal():
    info = dict(members=members())
    identity = TurnIdentity(info,who(1),"我戴上手套",[])
    state = identity.checkpoint("你戴好手套。")
    history = [dict(role="user",speaker=who(1),content="我戴上手套"),
               dict(role="assistant",content="你戴好手套。",wear_state=state)]
    compact = _compact_history_with_ai(lambda payload: {"choices":[{"message":{"content":"众人进屋。"}}]},
                                       "fake",history)
    other = TurnIdentity(info,who(2),"手套呢",compact)
    assert other.conflict("你戴着手套。")
    assert other.conflict("李白戴着黑色手套。")
    assert not other.conflict("韩川戴着手套。")
    assert not other.conflict("你戴着手套吗？")
    assert not other.conflict("你看见韩川戴着手套。")
    assert not TurnIdentity(info,who(1),"我摘下手套",compact).checkpoint("你摘下手套。")
    info["members"][0]["character_card"]["id"]="new"
    assert not TurnIdentity(info,who(2),"手套",compact).worn
    info["members"][0]["character_card"]["id"]="1"
    info["members"][1]["character_card"]["equipment"] = info["members"][0]["character_card"].pop("equipment")
    receiver = TurnIdentity(info,who(2),"手套",compact)
    assert not receiver.worn
    assert not receiver.conflict("你戴着手套。")


def test_old_history_and_two_pairs():
    info = dict(members=members())
    history = [dict(role="user",speaker=who(1),content="我戴着手套"),
               dict(role="assistant",content="你走进大厅。")]
    assert TurnIdentity(info,who(2),"看看",history).conflict("你戴着皮手套。")
    info["members"][1]["character_card"]["equipment"] = [dict(name="白手套")]
    assert not TurnIdentity(info,who(2),"看看",history).conflict("你戴着白手套。")


def test_carry_is_not_wear_or_transfer():
    info = dict(members=members())
    info["members"][0]["character_card"]["equipment"] = []
    first = TurnIdentity(info, who(1), "我带着手套", [])
    state = first.checkpoint("你走进屋。")
    second = TurnIdentity(info, who(2), "看看手套", [dict(role="assistant",wear_state=state)])
    assert second.carried["1"] == {"手套":False}
    assert not second.worn
    assert second.conflict("你用戴着手套的手推开门。")
    assert not second.conflict("你戴着手套的同伴站在门外。")
    assert not second.conflict("你注意到韩川的手套。")
    assert not second.held["2"]
