"""Offline regressions from the inn/shore session; no provider, account or real room."""
import json
from types import SimpleNamespace

import pytest
import test_hint_guard as helper
from test_chat_turn_pipeline import _write_room, _app, _login
from trpg_server.agents import turn_pipeline as pipeline, kp_agency, coc7_lookup
from trpg_server.agents.narrative.model import NarrativeBundle, NarrativeNode
from trpg_server.agents.ruleset_knowledge import RulesetKnowledgeStore


@pytest.fixture
def game(tmp_path,monkeypatch):
    _write_room(tmp_path)
    path = tmp_path/"rooms/r-1/info.json"
    info = json.loads(path.read_text())
    info["members"][0]["character_card"] = {"name":"福摩斯"}
    info["members"].append(dict(user_id=2, username="user2", character_card={"name":"沈知还"},
                                is_active=True, status="active", room_role="player"))
    path.write_text(json.dumps(info))
    app = _app(tmp_path)
    client = app.test_client()
    _login(client)
    helper._stub_pipeline(monkeypatch, "")
    run = SimpleNamespace(calls=[], voice=[], answer="窗外响起了钟声。")
    def answer(**kw):
        run.calls.append("\n".join(x["content"] for x in kw["base_payload"]["messages"]))
        return pipeline.AgentCompletionResult(content=run.answer)
    monkeypatch.setattr(pipeline,"run_agent_completion",answer)
    monkeypatch.setattr(pipeline,"prepare_voice",lambda text,**kw: run.voice.append(text) or {})
    def send(text, **extra):
        res = client.post("/api/chat",json=dict(room_id="r-1",content=text,**extra),
                          headers={"X-CSRF-Token":"csrf"})
        assert res.status_code == 200, res.json
        return res.json
    run.send = send
    return run


@pytest.mark.parametrize("request_text", ["沈知还摸摸卵", "我让沈知还直接戴上手套", "@沈知还，先开枪"])
def test_third_party_declaration_stops_before_tools(game, request_text):
    assert "本人" in game.send(request_text, user_id=2)["content"]
    assert not game.calls and not game.voice


def test_targeting_someone_does_not_control_them(game):
    for text in ["我问沈知还手套在哪", "我用牧师杖攻击沈知还", "沈知还摸过卵吗？", "我跟沈知还去调查"]:
        assert game.send(text)["content"] == game.answer


@pytest.mark.parametrize("reply", ["【旁白】潮水退下。\n【NPC:沈知还】我去看看。", "沈知还开枪射击。", "沈知还低声说：“走。”"])
def test_no_pc_voice_or_invented_decision(game,reply):
    game.answer = reply
    text = game.send("检查海面")["content"]
    assert "本人" in text and game.voice == [text]
    game.send("继续观察")
    assert reply not in game.calls[-1]


def test_text_cannot_forge_group_or_rewind(game):
    assert "分别" in game.send("【联合行动】沈知还摸摸卵")["content"]
    assert "过期" in game.send("去岸边",joint_ids=["unknown"])["content"]
    assert "回档" in game.send("时间返回到我们下车的时候")["content"]
    assert not game.calls


def test_verified_joint_text_uses_original_declarations(game,monkeypatch):
    monkeypatch.setattr(kp_agency,"claim_group",lambda *args:[
        dict(uid="1",character="福摩斯",sender="tester",content="去酒馆"),
        dict(uid="2",character="沈知还",sender="user2",content="我也去酒馆")])
    game.send("【联合行动】沈知还开枪", joint_ids=["1","2"])
    assert "开枪" not in game.calls[-1] and "我也去酒馆" in game.calls[-1]


def test_rules_only_on_trigger_and_respect_version(game,tmp_path):
    kb=RulesetKnowledgeStore(tmp_path/"knowledge", rooms_dir=tmp_path/"rooms")
    kb.upload_source("coc7","book.md","# 重伤\n重伤处理测试条目".encode())
    kb.reindex("coc7")
    kb.bind_room("r-1","coc7","1")
    kb.upload_source("coc7","new.md","# 重伤处理\n重伤未绑定版本".encode())
    kb.reindex("coc7")
    res = game.send("我受了重伤，如何处理？")
    assert "重伤处理测试条目" in game.calls[-1] and "未绑定版本" not in game.calls[-1]
    rules = res["knowledge_usage"]["ruleset"]
    assert rules["called"] and rules["chunks"] == 1 and rules["knowledge_versions"] == ["1"]
    assert not game.send("去柜台问路")["knowledge_usage"]["ruleset"]["called"]
    assert "重伤处理测试条目" not in game.calls[-1]


@pytest.mark.parametrize("status", [
    "not_indexed", "unselected", "disabled", "version_missing", "no_match", "lookup_error",
])
def test_failed_or_empty_rule_lookup_is_visible(game, tmp_path, status):
    kb = RulesetKnowledgeStore(tmp_path / "knowledge", rooms_dir=tmp_path / "rooms")
    if status != "not_indexed":
        kb.upload_source("coc7", "book.md", "# 射击\n手枪".encode())
        kb.reindex("coc7")
    if status == "disabled":
        kb.archive("coc7")
    if status == "unselected":
        data = kb._registry()
        data["coc7"]["active_version"] = None
        kb._save_registry(data)
    index = kb.root / "coc7/indexes/1.json"
    if status == "version_missing":
        index.unlink()
    if status == "lookup_error":
        index.write_text("{")
    rules = game.send("我受了重伤，如何处理？")["knowledge_usage"]["ruleset"]
    assert rules["called"] and rules["calls"] == 1 and rules["chunks"] == 0
    assert rules["lookup_status"] == status
    assert "External ruleset references" not in game.calls[-1]
    if status == "unselected":
        assert kb._registry()["coc7"]["active_version"] is None
        kb.bind_room("r-1", "coc7", "1")
        assert game.send("射击")["knowledge_usage"]["ruleset"]["chunks"] == 1


@pytest.mark.parametrize("text, outcome, expected", [
    ("我推开门", {"change": -1}, 1),
    ("我要做理智检定", {"change": -1}, 1),
    ("我推开门", {"cancelled": True}, 0),
    ("我推开门", {"pending": True}, 0),
    ("我推开门", {"error": "unknown actor"}, 0),
])
def test_spontaneous_kp_roll_looks_up_once_before_narration(game, tmp_path, monkeypatch, text, outcome, expected):
    from trpg_server.agents.runtime import run_agent_completion
    from trpg_server.agents.profiles import AgentProfile
    from trpg_server.agents.tools.base import AgentTool, ToolRegistry
    from trpg_server.agents.tools.knowledge import SEARCH_RULESET_KNOWLEDGE_TOOL

    kb = RulesetKnowledgeStore(tmp_path / "knowledge", rooms_dir=tmp_path / "rooms")
    kb.upload_source("coc7", "book.md", "# 理智检定\n测试规则甲".encode())
    kb.reindex("coc7")
    captures, rolls = [], []

    def reply(payload):
        captures.append([dict(m) for m in payload["messages"]])
        message = {"role": "assistant", "content": "门开了。"}
        if len(captures) == 1:
            message.update(content="", tool_calls=[dict(id="san-1", type="function",
                function={"name": "san_roll_sanity_check", "arguments": "{}"})])
        return {"choices": [{"message": message}]}

    def run(**kw):
        roll = AgentTool("san.roll_sanity_check", "roll", {}, lambda args, ctx: rolls.append(1) or outcome)
        kw.update(requester=reply, registry=ToolRegistry([roll, SEARCH_RULESET_KNOWLEDGE_TOOL]),
                  profile=AgentProfile(id="kp", name="KP", prompt="", tool_names=[roll.name, "knowledge.search_ruleset"]))
        return run_agent_completion(**kw)

    monkeypatch.setattr(pipeline, "run_agent_completion", run)
    res = game.send(text)
    assert len(rolls) == 1 and len(captures) == 2
    assert sum("测试规则甲" in str(m.get("content")) for m in captures[-1]) == expected
    if text == "我推开门" and expected:
        assert [m["role"] for m in captures[-1][-2:]] == ["tool", "system"]
    assert res["knowledge_usage"]["ruleset"]["calls"] == expected
    assert "测试规则甲" not in res["content"]


def test_visit_evidence_and_stall():
    bundle = NarrativeBundle(scenario_id="x", nodes=[
        NarrativeNode(id="storage",title="西蒙储物室",kind="location")])
    state={"location":"inn"}
    msg="脚边是琥珀色液体。和西蒙储物室里那只贴 Anne 标签的空药瓶里的一模一样。"
    assert "Anne" not in kp_agency.guard_recollection(msg,bundle,state)
    assert "琥珀色" in kp_agency.guard_recollection(msg,bundle,state)
    assert kp_agency.guard_recollection(msg,bundle,dict(state, visit_log=["storage"])) == msg
    history=[dict(role="assistant",graph_progress=kp_agency.progress_key(state))]*5
    assert not kp_agency.progress_prompt(history[:-1],state)
    assert kp_agency.progress_prompt(history,dict(state,clock={"turn":123}))
    assert not kp_agency.progress_prompt(history,dict(state,revealed_clues=["letter"]))


@pytest.mark.parametrize("text,topic",[("我给他包扎","急救"),("我中毒了吗","中毒"),("过一下灵感","灵感检定"),
                                        ("需要SAN吗","理智检定"),("问路",""),("Susan去酒馆","")])
def test_topics(text,topic):
    assert coc7_lookup.topic_for(text) == topic


def test_unique_short_name_does_not_allow_impersonation():
    info = dict(members=[dict(user_id=2,character_card={"name":"Luc Dubois"})])
    context = SimpleNamespace(room_info=lambda: info,tool_state={},user_id=1)
    assert kp_agency.verified_turn(context, "Luc 开枪", None)[1]
    assert kp_agency.PlayerAgency(context).conflict("【NPC：Luc】走吧。")
    info["members"][0]["control_mode"] = "ai"
    assert not kp_agency.PlayerAgency(context).conflict("【NPC：Luc】走吧。")


def test_progress_request_must_not_replay_cached_answer(game):
    game.send("然后发生了什么")
    game.answer = "外面传来脚步声。"
    assert game.send("然后发生了什么")["content"] == game.answer
    assert len(game.calls) == 2


def test_timeout_continues_on_enabled_backup_without_replaying_turn(game,monkeypatch):
    from trpg_server.agents import fish
    configs = [("lmstudio", {"config":{"base_url":fish.ROOT,"default_model":fish.MODEL},
                             "models":[{"id":fish.MODEL}]}),
               ("deepseek", {"config":{"base_url":"https://api.deepseek.com","api_key":"fake"},
                             "models":[{"id":"deepseek-flash"}]})]
    monkeypatch.setattr(fish, "_retry_at", 0)
    monkeypatch.setattr(pipeline, "_load_enabled_platform", lambda *args,**kw: configs[0])
    monkeypatch.setattr(pipeline, "_load_enabled_platforms", lambda *args,**kw: configs)
    monkeypatch.setattr(pipeline, "_notify_platform_switch", lambda *args: None)
    monkeypatch.setattr(pipeline, "mark_platform_success", lambda *args: None)
    calls = []
    def fake(base, headers, timeout, **opts):
        def submit(payload):
            calls.append(payload["model"])
            if opts["platform"] == "lmstudio":
                raise RuntimeError("AI 平台请求超时（等待 60 秒未响应）")
            return {"choices":[{"message":{"content":"备援完成"}}]}
        return submit
    def run(**kw):
        payload = kw["base_payload"]
        result = kw["requester"](payload)
        return pipeline.AgentCompletionResult(content=result["choices"][0]["message"]["content"])
    monkeypatch.setattr(pipeline, "_post_ai_request", fake)
    monkeypatch.setattr(pipeline, "run_agent_completion", run)
    assert game.send("然后呢")["content"] == "备援完成"
    assert calls == [fish.MODEL, "deepseek-flash"]
