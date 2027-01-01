"""No-board attacks still use the combat engine. A board binding must never downgrade."""
from unittest.mock import patch

import pytest
from test_dnd5e_combat import FakeContext, plugins, _card
from trpg_server.agents.tools import combat
from trpg_server.plugins import runtime


def test_boardless_attack_obeys_budget_and_real_monster_hp(tmp_path, plugins, monkeypatch):
    ctx = FakeContext(tmp_path, _card())
    monkeypatch.setattr(combat, "_roller", lambda sides: 10 if sides == 20 else 3)
    args = {"participants":["Aria", {"name":"Goblin","monster_id":"goblin","is_npc":True,"side":"enemy"}]}
    assert "error" not in combat.start_combat(args,ctx)
    assert runtime.get_service("veil-map","map_service")
    hp = combat._load_combat(ctx)["combatants"]["Goblin"]["hp"]
    order = dict(attacker="Aria", target="Goblin", attack_roll=18, request_id="a")
    assert combat.attack_combatant(order,ctx)["success"]
    state = combat._load_combat(ctx)
    assert state["combatants"]["Aria"]["budget"]["action"] == 0
    assert state["combatants"]["Goblin"]["hp"] == hp - 6
    assert "额度" in combat.attack_combatant(dict(order,request_id="b"),ctx)["error"]
    assert not (tmp_path/"plugins"/"veil-map").exists()


@pytest.mark.parametrize("case",["existing","dm","position","human","offline"])
def test_battle_map_never_downgrades_on_missing_target(tmp_path,plugins,monkeypatch,case):
    ctx = FakeContext(tmp_path, _card())
    args = {"participants":["Aria", {"name":"Goblin","monster_id":"goblin","is_npc":True,"side":"enemy"}]}
    assert "error" not in combat.start_combat(args,ctx)
    if case in ("existing","offline"):
        (tmp_path/"plugins"/"veil-map").mkdir(parents=True)
    if case=="offline":
        original = runtime.get_service
        monkeypatch.setattr(runtime, "get_service", lambda p,s: None if p=="veil-map" else original(p,s))
    if case in ("dm","position"):
        state = combat._load_combat(ctx)
        state["combatants"]["Goblin"]["position" if case=="position" else "dm_opening"] = {
            "scene_id":"hall","cell":{"x":2,"y":3}}
        monkeypatch.setattr(combat, "_load_combat",lambda context:state)
    if case=="human":
        info=ctx.room_info()
        monkeypatch.setattr(ctx,"room_info",lambda:dict(info,kp_control="human_assisted"))
    with patch.object(combat, "_attack_d20", side_effect=AssertionError("unchecked attack")):
        result=combat.attack_combatant(dict(attacker="Aria",target="Goblin",attack_roll=18),ctx)
    assert ("战桌不可用" if case=="offline" else "战斗棋子") in result["error"]
