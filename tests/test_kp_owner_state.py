"""Regressions from the sand-circle scene, using synthetic cards only."""
from trpg_server.agents.kp_identity import TurnIdentity


def table():
    return {"members": [
        {"user_id": 1, "character_card": {"id": "shen", "name": "沈知还", "equipment": []}},
        {"user_id": 2, "character_card": {"id": "ed", "name": "Edward", "equipment": []}},
    ]}


def turn(info, uid, text, state=None, location="沙圈", **kwargs):
    history = [{"role": "assistant", "wear_state": state}] if state else []
    return TurnIdentity(info, {"user_id": uid}, text, history,
                        room_state={"narrative": {"location": location}, **kwargs})


def test_sand_circle_gloves_survive_an_intervening_turn_without_implicitly_granting_inventory():
    info = table()
    state = turn(info, 1, "仔细观察兜帽人").checkpoint("手套脱了搁在沙圈边上，五指之间挂着细丝。")
    other = turn(info, 2, "开枪", state)
    assert '手套' not in other.directive()
    state = other.checkpoint("子弹穿过兜帽。")
    pickup = turn(info, 1, "直接拿走手套。", state)
    assert "手套" in pickup.directive()
    assert pickup.conflict("沙圈旁没有手套。")
    assert not pickup.conflict("手套已被人收走了，现在这里没有手套。")
    state = pickup.checkpoint(pickup.clarification)
    follow = turn(info, 1, "我直接拿走戴上", state)
    assert not follow.worn and follow.action == ("戴上", "手套")
    state = follow.checkpoint("沈知还拿起手套，戴上了。四周没有别的动静。")
    assert state["1"]["items"] == {"手套": False}
    assert not state["1"]["seen"]
    assert info == table()
    ed = turn(info, 2, "去东边海面", state)
    assert ed.conflict("Edward 跨过雾缘的第一步没有阻力。手套上那根绷直的线猛地一紧，带着他的手臂往东边偏。")
    assert not ed.conflict("Edward 看着沈知还走进海里。手套上那根线一紧，带着他的手臂往东偏。")
    assert not ed.conflict("沈知还抬起戴着手套的手。")
    assert not ed.conflict("你看看沈知还的手套。")
    assert turn(info, 2, "我戴上手套", state).conflict("你戴上手套。")
    assert turn(info, 2, "【联合行动】", state).conflict("Edward 戴着手套。")
    assert not turn(info, 2, "【联合行动】", state).conflict("你戴着手套。")


def test_sightings_are_temporary_and_scoped():
    info = table()
    state = turn(info, 1, "观察").checkpoint("沙地上搁着一副黑色手套。")
    assert "手套" in state["1"]["seen"]
    assert not turn(info, 1, "我直接拿走戴上", state, location="车站").action
    assert not turn(info, 1, "我直接拿走戴上", state).checkpoint("你无法拿到手套。")["1"]["items"]
    assert not turn(info, 1, "我直接拿走戴上", state).checkpoint("你望向手套。")["1"]["items"]
    for _ in range(6):
        state = turn(info, 2, "观察", state).checkpoint("潮水涨起来。")
    assert not state
    state = turn(info, 1, "观察").checkpoint("桌上放着一副手套，旁边放着一顶帽子。")
    assert not turn(info, 1, "我直接拿走戴上", state).action


def test_ongoing_conditions_are_bound_to_verified_player_and_active_combat():
    info = table()
    info["members"][0]["character_state"] = dict(current_hp=4, max_hp=10, major_wound=True)
    combat = dict(active=True, combatants={
        "shen": dict(is_player=True,user_id=1,name="沈知还",poisoned=True, poison={"damage":"secret"}),
        "ed": dict(is_player=False,user_id=2,name="Edward",poisoned=True)})
    ed = turn(info, 2, "他中毒了吗？", combat=combat, poison_queue=[{"target":"Edward", "damage":"secret"}])
    assert ed.conditions == {"1": ["重伤", "中毒", "受伤"]}
    assert "secret" not in ed.directive()
    assert ed.conflict("你仍然中毒。")
    assert ed.conflict("Edward 依然重伤。")
    assert not ed.conflict("沈知还仍然中毒。")
    assert not ed.conflict("你仍然中毒吗？")
    assert not ed.conflict("你被刺伤，开始中毒。")
    assert not ed.checkpoint("沈知还仍然中毒。")
    info["members"][0]["character_state"].update(current_hp=10, major_wound=False)
    combat["active"] = False
    assert not turn(info, 1, "看看", combat=combat).conditions


def test_compaction_and_late_inventory_receipt():
    from trpg_server.routes.chat_helpers import _compact_history_with_ai

    info = table()
    seen = turn(info, 1, "观察沙圈").checkpoint("手套搁在沙地上。")
    history = [{"role": "assistant", "content": "手套搁在沙地上。", "wear_state": seen}]
    compressed = _compact_history_with_ai(
        lambda payload: {"choices": [{"message": {"content": "沙地上留下了痕迹。"}}]}, "fake", history)
    pickup = TurnIdentity(info, {"user_id": 1}, "我拿起来戴上", compressed,
                          room_state={"narrative": {"location": "沙圈"}})
    assert pickup.action == ("戴上", "手套")
    state = pickup.checkpoint("你拿起皮手套，戴上了。")
    assert state["1"]["items"] == {"手套": False}
    info["members"][0]["character_card"]["equipment"] = [{"name": "旧皮手套", "quantity": 1}]
    state = turn(info, 2, "看看", state).checkpoint("屋里光线很暗。")
    assert state["1"]["items"] == {"手套": True}
    info["members"][1]["character_card"]["equipment"] = info["members"][0]["character_card"].pop("equipment")
    receiver = turn(info, 2, "看看", state)
    assert not receiver.worn and not receiver.conflict("你拿起自己的手套。")
    assert not turn(info, 2, "我戴上手套", state).checkpoint("请由沈知还本人决定如何回应。")


def test_http_conditions_checked_before_speech(tmp_path, monkeypatch):
    import json
    import test_hint_guard as helper
    from test_chat_turn_pipeline import _write_room, _app, _login
    from trpg_server.agents import turn_pipeline as pipeline

    _write_room(tmp_path)
    path = tmp_path / "rooms/r-1/info.json"
    info = json.loads(path.read_text())
    info["members"] = table()["members"]
    info["members"][0].update(role="ADMIN", room_role="owner", username="tester",
                              character_state={"major_wound": True, "current_hp": 3, "max_hp": 10})
    info["members"][1].update(role="USER", room_role="player", username="user2")
    path.write_text(json.dumps(info))
    helper._stub_pipeline(monkeypatch, "你仍然重伤。")
    spoken = []
    monkeypatch.setattr(pipeline, "prepare_voice", lambda text, **kw: spoken.append(text) or {})
    client = _app(tmp_path).test_client()
    _login(client, 2, "user2", "USER")
    response = client.post("/api/chat", json=dict(room_id="r-1", content="请看看我的情况"),
                           headers={"X-CSRF-Token": "csrf"})
    assert response.status_code == 200, response.json
    assert "身体状态的归属" in response.json["content"]
    assert response.json["content"] == spoken[-1]
