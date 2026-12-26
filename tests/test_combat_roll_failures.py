"""Exercise real combat routes and submitted dice. Socket delivery alone is stubbed."""
import pytest

from test_kp_reply_quotes import room
from test_coc7_audit_fixes import _card
from trpg_server import room_rules
from trpg_server.agents import player_roll
from trpg_server.agents.context import AgentRequestContext
from trpg_server.agents.room_state import load_room_state, mutate_room_state
from trpg_server.agents.tools import combat
from trpg_server.combat.registry import unarmed_weapon
from trpg_server.routes import dice_rolls

URL = "/api/rooms/r-1/combat"
DICE = "/api/rooms/r-1/dice-requests/"
ATTACK = dict(action="attack", actor="韩川", target="影子", defense="none")


@pytest.fixture
def fight(room, monkeypatch):
    info = room_rules.load_room_info(room.directory)
    info["members"][0]["character_card"] = _card("c1", "韩川", skills=[{"name": "格斗", "value": 80}])
    room_rules.save_room_info(room.directory, info)
    ctx = AgentRequestContext(room_id="r-1", room_dir=room.directory, user_id=1)
    result = combat.start_combat({"participants": ["韩川", {"name": "影子", "is_npc": True, "dex": 10, "max_hp": 40}]}, ctx)
    assert result["current"] == "韩川"
    events = []
    monkeypatch.setattr(dice_rolls, "_ROLL_RATE_HITS", {})
    monkeypatch.setattr(player_roll, "_PENDING", {})
    monkeypatch.setattr(player_roll, "_BROADCASTER", lambda kind, data: events.append((kind, data)))
    room.events = events
    room.combat = lambda: load_room_state(room.directory)["combat"]
    yield room
    for request_id in list(player_roll._PENDING):
        player_roll._remove(request_id)


def request(fight, **params):
    res = fight.a.post(URL + "/action", json={**ATTACK, **params})
    assert res.status_code == 200, res.json
    return res.json["data"]["request_id"]


def test_default_unarmed_is_valid_without_weapon_record_and_settles_once(fight, monkeypatch):
    monkeypatch.setattr(player_roll, "reroll_config_for_context", lambda _: ("unlimited", -1))
    panel = fight.a.get(URL).json["data"]
    weapon = unarmed_weapon("coc7")["name"]
    assert panel["weapons"][0]["name"] == weapon
    rid = request(fight, weapon=weapon)
    assert not fight.events[0][1]["reroll"]["enabled"]
    hp = fight.combat()["combatants"]["影子"]["hp"]
    path = DICE + rid
    assert fight.a.post(path + "/begin", json={}).status_code == 200
    response = fight.a.post(path + "/faces", json={"faces": [0, 1]})
    assert response.status_code == 200, response.json
    assert response.json["data"]["summary"]
    settled = fight.combat()
    assert settled["turn"] == 1 and settled["combatants"]["影子"]["hp"] < hp
    fight.a.post(path + "/faces", json={"faces": [9, 9]})
    fight.a.post(path + "/complete", json={})
    assert fight.combat() == settled
    assert [kind for kind, _ in fight.events].count("player_dice_rolled") == 1


@pytest.mark.parametrize("fields", [
    {"target": "韩川"}, {"target": ""}, {"target": "没来的人"},
    {"action": "shoot", "weapon": "徒手"}, {"action": "shoot", "target": ""},
    {"defense": "unknown"}, {"weapon": "无此武器"}, {"action": "maneuver"},
])
def test_refuse_invalid_action_before_opening_table(fight, fields):
    before = fight.combat()
    response = fight.a.post(URL + "/action", json={**ATTACK, **fields})
    assert response.status_code == 400 and response.json["message"]
    assert not fight.events and not player_roll.active_pending_info("r-1")
    assert fight.combat() == before


@pytest.mark.parametrize("path", ["faces", "roll", "force", "fallback", "timeout"])
def test_rejected_attack_releases_table_and_reports_reason(fight, monkeypatch, path):
    monkeypatch.setattr(combat, "attack_combatant", lambda *_: {"error": "武器已失效"})
    before = fight.combat()
    rid = request(fight)
    if path == "timeout":
        player_roll._expire(rid)
    else:
        endpoint = "faces" if path == "fallback" else path
        res = fight.a.post(DICE + rid + "/" + endpoint, json={"faces": [2, 4], "fallback": path == "fallback"})
        assert res.status_code == 409, res.json
        assert res.json["error"] == "resolve_failed" and "武器已失效" in res.json["message"]
    assert not player_roll.active_pending_info("r-1")
    assert fight.combat() == before
    assert [kind for kind, _ in fight.events] == ["player_dice_request", "player_dice_cancelled"]
    assert "武器已失效" in fight.events[-1][1]["summary"]
    assert not player_roll.complete_roll("r-1", rid, 1)[0]


def test_immediate_rejection_never_claims_success(fight, monkeypatch):
    monkeypatch.setattr(player_roll, "_BROADCASTER", None)
    monkeypatch.setattr(combat, "attack_combatant", lambda *_: {"error": "武器已失效"})
    res = fight.a.post(URL + "/action", json=ATTACK)
    assert res.status_code == 400 and "武器已失效" in res.json["message"]


def test_turn_change_before_result_rejects_stale_attack(fight):
    rid = request(fight)
    mutate_room_state(fight.directory, lambda state: state["combat"].update(turn=1))
    before = fight.combat()
    res = fight.a.post(DICE + rid + "/faces", json={"faces": [0, 1]})
    assert res.status_code == 409 and "回合已变更" in res.json["message"]
    assert fight.combat() == before
    assert not player_roll.active_pending_info("r-1")


def test_attack_exception_after_valid_faces_does_not_retry_on_timeout(fight, monkeypatch):
    attempts = []

    def broken(*_):
        attempts.append(True)
        raise ValueError("private details")

    monkeypatch.setattr(combat, "attack_combatant", broken)
    rid = request(fight)
    response = fight.a.post(DICE + rid + "/faces", json={"faces": [2, 4]})
    assert response.status_code == 409 and "private details" not in response.json["message"]
    assert "核对战斗记录" in response.json["message"]
    player_roll._expire(rid)
    assert len(attempts) == 1 and not player_roll.active_pending_info("r-1")


def test_real_miss_is_settled_and_advances_turn(fight):
    rid = request(fight)
    before = fight.combat()["combatants"]["影子"]["hp"]
    response = fight.a.post(DICE + rid + "/faces", json={"faces": [9, 9]})
    assert response.status_code == 200 and response.json["data"]["success"] is False
    assert fight.combat()["turn"] == 1 and fight.combat()["combatants"]["影子"]["hp"] == before
    assert fight.events[-1][0] == "player_dice_rolled"


def give_pistol(fight):
    info = room_rules.load_room_info(fight.directory)
    info["members"][0]["character_card"]["weapons"] = [
        {"name": "手枪", "skill": "射击(手枪)", "damage": "1D6", "range": "15 yards", "attacks": "1", "ammo": "6"}
    ]
    room_rules.save_room_info(fight.directory, info)


def test_ranged_card_consumes_ammo_once_and_npc_panel_does_not_borrow_it(fight):
    give_pistol(fight)
    panel = fight.a.get(URL).json["data"]
    assert {w["name"] for w in panel["weapons"]} == {"手枪", unarmed_weapon("coc7")["name"]}
    rid = request(fight, action="shoot", weapon="手枪")
    path = DICE + rid + "/faces"
    response = fight.a.post(path, json={"faces": [0, 1]})
    assert response.status_code == 200, response.json
    fight.a.post(path, json={"faces": [0, 2]})
    assert fight.combat()["combatants"]["韩川"]["ammo"]["手枪"] == 5
    next_panel = fight.a.get(URL).json["data"]
    assert next_panel["current"] == "影子" and next_panel["can_act"]
    assert [w["name"] for w in next_panel["weapons"]] == [unarmed_weapon("coc7")["name"]]
    assert [item["name"] for item in next_panel["targets"]] == ["韩川"]


def test_empty_gun_and_weapon_mismatch_are_rejected_before_rolling(fight):
    give_pistol(fight)
    mutate_room_state(fight.directory, lambda s: s["combat"]["combatants"]["韩川"].update(ammo={"手枪": 0}))
    before = fight.combat()
    for action, reason in (("attack", "远程武器"), ("shoot", "弹药耗尽")):
        response = fight.a.post(URL + "/action", json={**ATTACK, "action": action, "weapon": "手枪"})
        assert response.status_code == 400 and reason in response.json["message"]
    assert fight.combat() == before and not fight.events


@pytest.mark.parametrize("defense", ["dodge", "counter", "none"])
def test_failed_attack_never_damages_on_two_failures(fight, monkeypatch, defense):
    """A submitted attack needs at most one extra percentile roll (the opponent's)."""
    calls = []
    def defense_die(*args, **kwargs):
        calls.append(91)
        return 91, []
    monkeypatch.setattr(combat, "_percentile_roll", defense_die)
    before = fight.combat()["combatants"]
    rid = request(fight, defense=defense)
    response = fight.a.post(DICE + rid + "/faces", json={"faces": [9, 0]})
    assert response.status_code == 200 and response.json["data"]["success"] is False
    assert calls == ([] if defense == "none" else [91])
    after = fight.combat()["combatants"]
    assert {n: x["hp"] for n, x in before.items()} == {n: x["hp"] for n, x in after.items()}
    assert after["影子"]["reactions_this_round"] == (0 if defense == "none" else 1)


def test_melee_failure_and_counter_outcomes():
    from trpg_server.combat.rulesets.coc7 import Coc7Ruleset
    rules = Coc7Ruleset()
    for attacker in ("failure", "fumble"):
        for defender in ("failure", "fumble"):
            for mode in ("dodge", "counter"):
                assert rules.resolve_melee(attacker, defender, mode) == "miss"
    assert rules.resolve_melee("failure", "regular", "counter") == "counter_hit"
    assert rules.resolve_melee("regular", "regular", "counter") == "hit"
    assert rules.resolve_melee("regular", "regular", "dodge") == "miss"
