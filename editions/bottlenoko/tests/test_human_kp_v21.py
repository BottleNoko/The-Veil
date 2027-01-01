"""Keeper-only projections and isolated Edge flows."""
import json
from copy import deepcopy
from types import SimpleNamespace as NS

import pytest

from test_human_kp_p1 import game
from test_human_kp_p2 import table
from test_human_kp_p6 import PAGE, hearth, run_layout
from trpg_server import keeper_table as kt
from trpg_server.ruleset.coc7 import traits


@pytest.fixture
def party(table):
    members = table.read()["members"]
    m = members[3]
    m["character_card"]["attributes"].update(INT=70, LUC=45)
    m["character_card"]["background"] = {"significantPeople": "故人"}
    m["character_state"]["growth_marks"] = [{"skill": "侦查"}, {"skill": "信用评级"}]
    extra = deepcopy(m)
    extra.update(user_id=5, username="extra")
    extra["character_card"].update(id="5", name="第五人")
    table.write(members=members+[extra])
    return table


def test_private(party, monkeypatch):
    g = party
    p = next(p for p in g.book(3)["players"] if p["user_id"] == "4")
    assert p["passives"]["侦查"] == 75 and p["passives"]["灵感"] == 70
    assert p["bonds"]["重要之人"] == "故人" and p["growth_marks"] == ["侦查"]
    args = dict(user_id=4, skill="侦查", difficulty="hard")
    before = g.read(), list(g.events), g.db.read_bytes()
    r = g.action(2, "pc_secret_check", **args)["check"]
    assert r["target"] == 37 and r["success"] == (r["roll"] <= 37)
    g.action(3, "pc_secret_check", 409, recipient_card="old", **args)
    for kind in ("realtime", "summary", "phobia", "mania"):
        assert g.action(3, "roll_madness", kind=kind)["draft"]["text"]
    assert traits.count("mania") == traits.count("phobia") == 100
    assert before == (g.read(), g.events, g.db.read_bytes())
    for op in ("pc_secret_check", "intel_batch", "roll_madness", "sanity_check"):
        g.action(4, op, 403)
    g.write(archived=True)
    for op in ("pc_secret_check", "intel_batch", "roll_madness", "sanity_check"):
        g.action(3, op, 409)


def test_batch(party, monkeypatch):
    g = party
    guide = g.view()["guide"]
    args = dict(user_ids=["1","4"], body="分队信息", recipient_cards=guide["bindings"], branch=guide["branch"])
    for patch in (dict(recipient_cards={"1":"id:1","4":"wrong"}), dict(branch="stale")):
        g.action(2, "intel_batch", 409, **{**args, **patch})
        assert not g.personal(1)["private_intel"]
    with monkeypatch.context() as mp:
        from trpg_server import keeper
        original = keeper.deliver
        def fail(info, member, data, db):
            if str(member["user_id"]) == "4":
                raise ValueError("rollback")
            original(info, member, data, db)
        mp.setattr(keeper, "deliver", fail)
        g.action(2, "intel_batch", 400, **args)
        assert not g.personal(1)["private_intel"]
    g.action(2, "intel_batch", **args)
    for uid in (1,4):
        assert len(g.personal(uid)["private_intel"]) == 1
    assert not g.personal(5)["private_intel"]


@pytest.mark.parametrize("roll,int_roll,after,status", [(20,1,59,"none"),(76,5,54,"temporary"),
    (100,99,50,"none"),(99,99,54,"none")])
def test_sc(party, monkeypatch, roll, int_roll, after, status):
    g = party
    dice = iter([roll]+([6] if roll in (76,99) else [])+[int_roll,9,2,1,1])
    monkeypatch.setattr(kt,"die",lambda n: next(dice))
    args = dict(user_id=4, recipient_card="id:4", success_loss="1", failure_loss="1D10", source="秘密怪物")
    g.action(3,"sanity_check",409,**dict(args,recipient_card="old"))
    r = g.action(3,"sanity_check",publish_public=True,**args)
    assert r["san_before"] == 60 and r["san_after"] == after and r["insanity_triggered"] == status
    assert g.read()["members"][3]["character_state"]["current_san"] == after
    assert (r["int_check"] or {}).get("roll") == (int_roll if after<=55 else None)
    if status=="temporary":
        assert r["draft"]["roll"]==9
        secret = r["draft"]["text"]
        assert not g.personal(4)["private_intel"]
        raw = json.dumps([g.events,g.read(),g.personal(1),g.personal(4)],ensure_ascii=False)
        raw += "".join(f.read_text() for f in g.directory.rglob("*.json*"))
        assert "秘密怪物" not in raw and secret.split(" · ")[0] not in raw
        g.action(2,"intel",user_id=4,recipient_card="id:4",body=secret)
        assert g.personal(4)["private_intel"][0]["text"]==secret and not g.personal(1)["private_intel"]


def test_daily(party,monkeypatch):
    monkeypatch.setattr(kt,"die",lambda n:1)
    for i in range(3):
        r=party.action(2,"sanity_check",user_id=4,recipient_card="id:4",success_loss="4",failure_loss="4")
        assert not r["int_check"] and r["insanity_triggered"]==("indefinite" if i==2 else "none")


def test_links():
    nodes=[NS(id=k,title=k,kind="location") for k in "abc"]
    edges=[NS(from_id="x",to_id="b",hard=True),NS(from_id="c",to_id="x",hard=False)]
    links=kt.locations(NS(bundle=NS(nodes=nodes,edges=edges)),dict(id="x",parent="a"))
    assert {r["id"]:r["hard"] for r in links}==dict(a=False,b=True,c=False)


@pytest.mark.parametrize("width,height", [(1440,900),(1280,800)])
def test_ui(hearth,tmp_path,width,height):
    page=PAGE.replace("// V2 additional flows", FLOWS).replace("const writes=[];", """
 snapshots[0].players[0].bonds={'重要之人':'故人'};
 snapshots[0].players[0].growth_marks=['侦查'];
 snapshots[0].extensions.ai_enabled=true;
 const writes=[];""").replace("if(options.body){", """if(options.body){
 const payload=JSON.parse(options.body);
 const mock={pc_secret_check:{check:{summary:'侦查困难成功'}},
 sanity_check:{roll:70,success:false,san_before:60,san_after:54,int_check:{roll:4,target:55,success:true},
 insanity_triggered:'temporary',draft:{text:'幻觉草稿'}}}[payload.action];
 if(mock){writes.push(payload);return {ok:true,json:async()=>mock}}
 """)
    run_layout(hearth,tmp_path,width,height,page)


FLOWS=r"""
 await click('调查员');readable();fit();
 check(list.textContent.includes('故人'),'bonds');
 $('.iv-passives button').click();await wait();
 check(list.textContent.includes('侦查困难成功')&&writes.at(-1).action==='pc_secret_check','matrix');
 await click('清除',list);
 const esc=()=>root.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}));
 $('.iv-party button').click();await wait();
 await click('执行理智检定',$('.iv-pop'));esc();await wait();check(!$('.iv-confirm')&&$('.iv-pop').children.length,'cancel');
 await click('执行理智检定',$('.iv-pop'));await click('确认');
 check($('.iv-pop').textContent.includes('临时疯狂'),'sc');
 await click('密封私发给该调查员',$('.iv-pop'));
 check($('.iv-confirm').textContent.includes('不送达'),'preview');
 await click('确认');check(writes.at(-1).body==='幻觉草稿','sealed');
 esc();check(!$('.iv-pop').children.length&&root.classList.contains('iv-docked'),'close card');
 await click('设时');esc();check($('.iv-time-editor').hidden&&root.classList.contains('iv-docked'),'close time');
 await click('台本');const batch=$('.iv-batch');batch.open=true;batch.querySelector('button').click();
 batch.querySelector('textarea').value='描写';await click('核对并群发',batch);
 check($('.iv-confirm').textContent.includes('将送达')&&$('.iv-confirm').textContent.includes('不送达'),'batch');
 await click('确认');check(writes.at(-1).action==='intel_batch'&&writes.at(-1).user_ids.length,'batch write');
 await click('剧本');await click('规则与遭遇');readable();check(list.textContent.includes('守密人帷幕速查'),'screen');
 await click('结局');check(list.textContent.includes('本局可成长技能预览')&&list.textContent.includes('侦查'),'growth');
 await click('线索与资料');await click('尚未揭示');readable();
 const count=writes.length;await click('向低语求软引导');check(writes.length===count&&document.activeElement.value.includes('三线索'),'draft');
 check(!dialogs,'native dialog');await click('人物与战斗');await click('NPC');
"""


def test_structured_bout_and_permanent(party,monkeypatch):
    g=party
    g.write(house_rules={"coc7_sanity_state":True,"coc7_sanity_bout":True})
    monkeypatch.setattr(kt,"die",lambda n:1)
    args=dict(success_loss="5",failure_loss="1D20",recipient_card="id:4",user_id=4)
    r=g.action(3,"sanity_check",**args)
    assert r["insanity_triggered"]=="temporary"
    m=g.read()["members"][3]["character_state"]["mental"]
    assert m["insanity"]["type"]=="temporary" and "失忆" not in json.dumps(m,ensure_ascii=False)
    r=g.action(3,"sanity_check",**args)
    assert r["san_after"]==55
    r=g.action(3,"sanity_check",user_id=5,recipient_card="id:5",success_loss="60",failure_loss="60")
    assert r["san_after"]==0 and r["insanity_triggered"]=="permanent"


def test_low_san_fumble_and_validation(party,monkeypatch):
    g=party
    members=g.read()["members"]
    members[3]["character_state"]["current_san"]=40
    g.write(members=members)
    args=dict(success_loss="0",failure_loss="1D6",recipient_card="id:4",user_id=4)
    for patch in (dict(success_loss="-1"),dict(source="密"*121),dict(failure_loss="1D9000")):
        g.action(3,"sanity_check",400,**{**args,**patch})
    monkeypatch.setattr(kt,"die",lambda n:96 if n==100 else 1)
    r=g.action(3,"sanity_check",**args)
    assert r["san_after"]==34 and not r["success"]
    g.write(ruleset_id="dnd5e")
    # 规则集切换后 CoC 手册在进入动作分派前拒绝整条路由。上面的错误参数仍须返回 400。
    before = g.read()
    g.action(3,"sanity_check",403,**args)
    g.action(3,"pc_secret_check",403,user_id=4,skill="侦查")
    assert g.read() == before
