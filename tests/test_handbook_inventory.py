import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from trpg_server.agents import turn_pipeline as pipeline
from trpg_server.agents.tools.inventory import prepare, decide
from trpg_server.agents.context import AgentRequestContext
from trpg_server import room_rules, character_service
from test_chat_turn_pipeline import _app, _write_room, _login, FakeKnowledgeBase


def fake_llm(payload):
    names = [t["function"]["name"] for t in payload["tools"]]
    assert "character_resolve_inventory" in names and "character_add_item" not in names
    msg = dict(role="assistant", content="你们确认了这次行动。")
    if payload["messages"][-1]["role"] != "tool":
        msg.update(content="",tool_calls=[dict(id="inv1",type="function",function={
            "name":"character_resolve_inventory","arguments":'{"approve":true}'})])
    return dict(choices=[dict(message=msg)])


def bind(info):
    info["members"][0]["character_card"] = dict(id="c1",name="韩",equipment=[
        dict(name="钥匙",quantity=1),dict(name="绷带",quantity=4,weight="1",notes="白色")],
        weapons=[dict(name="手枪",damage="1d10",skill="射击")])
    info["members"][1]["character_card"] = dict(id="c2",name="李",equipment=[],weapons=[])


def test_inventory(tmp_path):
    _write_room(tmp_path)
    client = _app(tmp_path).test_client()
    _login(client)
    directory = tmp_path/"rooms/r-1"
    info = room_rules.load_room_info(directory)
    info["members"].append(dict(user_id=2,username="user2",is_active=True))
    bind(info)
    room_rules.save_room_info(directory,info)

    def cards():
        return [m["character_card"] for m in room_rules.load_room_info(directory)["members"]]

    def ctx(text):
        c = AgentRequestContext(room_id="r-1",room_dir=directory,user_id=1,request_content="【背包】"+text)
        assert prepare(c)
        return c

    def approve(c):
        return decide({"approve":True}, c)

    with patch.multiple(pipeline,_load_enabled_platform=lambda *a,**k:("fake",{"config":{"api_key":"k","base_url":"http://fake.local/v1"}}),
                        _load_enabled_platforms=lambda *a,**k:[],_post_ai_request=lambda *a,**k:fake_llm,
                        KnowledgeBaseService=FakeKnowledgeBase):
        for text in ["使用物品「钥匙」×1〔abcdef111111〕，打开门","消耗物品「绷带」×1〔abcdef222222〕","转交物品「绷带」×2 给「李」#2〔abcdef333333〕"]:
            response = client.post("/api/chat",json={"room_id":"r-1","content":"【背包】"+text,"user_id":2},headers={"X-CSRF-Token":"csrf"})
            result=response.get_json()
            assert response.status_code==200,result
            assert "【背包回执】" in result["content"] and "未执行" not in result["content"],result
            print(result["content"])
    a,b=cards()
    assert [x["quantity"] for x in a["equipment"]]==[1,1]
    assert b["equipment"][0]["quantity"]==2 and b["equipment"][0]["weight"]=="1"
    try:
        ctx("消耗物品「绷带」×2〔abcdef444444〕")
        assert False
    except ValueError:
        pass
    reject=ctx("消耗物品「绷带」×1〔abcdef555555〕")
    assert decide({"approve":False},reject)["ok"]
    assert cards()==[a,b]
    first=ctx("转交武器「手枪」×1 给「李」#2〔abcdef666666〕")
    second=ctx("转交武器「手枪」×1 给「李」#2〔abcdef666666〕")
    with ThreadPoolExecutor(2) as pool:
        assert all(x["ok"] for x in pool.map(approve,[first,second]))
    assert not cards()[0]["weapons"] and len(cards()[1]["weapons"])==1
    assert cards()[1]["weapons"][0]["damage"]=="1d10"
    request=ctx("转交物品「钥匙」×1 给「李」#2〔abcdef777777〕")
    info=room_rules.load_room_info(directory)
    info["members"][1]["character_card"]["id"]="new"
    room_rules.save_room_info(directory,info)
    assert "error" in approve(request)
    assert cards()[0]["equipment"][0]["name"]=="钥匙"
    info=room_rules.load_room_info(directory)
    m=info["members"][0]
    room_rules.add_item(directory,info,m,name="新道具",quantity=1)
    assert approve(ctx("消耗物品「新道具」×1〔abcdef888888〕"))["ok"]
    m=room_rules.load_room_info(directory)["members"][0]
    changes=room_rules._pending_write_changes(m,m["character_card"],m["character_state"])
    payload={}
    for change in changes:
        character_service._apply_item_change(payload,{"equipment":[{"name":"钥匙","quantity":1},{"name":"绷带","quantity":4}]},change)
    assert payload["equipment"]==[{"name":"钥匙","quantity":1},{"name":"绷带","quantity":1}]
    print("PASS opening kit, denied, stale card, stock, concurrent retry, archive")


if __name__=="__main__":
    with TemporaryDirectory() as folder:
        test_inventory(Path(folder))

def test_opening(tmp_path):
    from trpg_server.agents.tools.character_items import execute_add_character_item
    _write_room(tmp_path)
    directory = tmp_path/"rooms/r-1"
    info = room_rules.load_room_info(directory)
    info["members"].append(dict(user_id=2,username="user2",is_active=True))
    bind(info)
    room_rules.save_room_info(directory,info)
    ctx=AgentRequestContext(room_dir=directory,room_id="r-1",user_id=1,tool_state={"opening_inventory":True})
    def give(name,n):
        return execute_add_character_item(dict(player_name="tester",name=name,quantity=n),ctx)
    assert give("钥匙",1)["skipped"]
    assert give("绷带",6)["quantity"]==2
    assert give("绷带",6)["skipped"]
    assert give("手电筒",1)["ok"]
    assert [r["quantity"] for r in ctx.room_info()["members"][0]["character_card"]["equipment"]]==[1,6,1]
    print("PASS opening stock and shortfall")


if __name__=="__main__":
    with TemporaryDirectory() as folder:
        test_opening(Path(folder))
