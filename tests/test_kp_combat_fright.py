"""A split party and a renamed opponent must not restart an unresolved fight."""
from concurrent.futures import ThreadPoolExecutor

import pytest

from test_coc7_audit_fixes import _room_dir
from test_san_incidents import _investigator, _tool
from trpg_server.agents.context import AgentRequestContext
from trpg_server.agents.room_state import load_room_state, mutate_room_state, save_room_state
from trpg_server.agents.tools import combat, dice


@pytest.fixture
def room(tmp_path, monkeypatch):
    monkeypatch.setattr(dice, "_player_online", lambda *_: False)
    members = [_investigator(), _investigator(2, "林"), _investigator(3, "白")]
    path = _room_dir(tmp_path, {"id": "r-1", "members": members})
    save_room_state(path, {"narrative": {"party_split": True, "party_locations": {
        "card-1": "street", "2": "street", "3": "beach",
    }}})
    return path


def _ctx(room, text="继续战斗"):
    return AgentRequestContext(room_id="r-1", room_dir=room, user_id=1, request_content=text)


def _start(ctx, npc="坡道上的湿影", players=("Luc Dubois", "林")):
    return combat.COMBAT_START_TOOL.handler(
        {"participants": [*players, {"name": npc, "is_npc": True, "hp": 20}]}, ctx)


def test_guard_renamed_same_encounter_and_precombat_fright(room, monkeypatch):
    first = _ctx(room, "继续接下来地区的战斗")
    for player in ("user1", "林"):
        _tool(first, "0/1d6", name=player, source="深潜者", event_id="main-street-wet-figure-1")
    assert _start(first)["active"]
    combat.next_turn({}, first)
    saved = load_room_state(room)["combat"]
    for text, enemy in (("继续下一个战斗", "坡道上的水痕"), ("下一个地点战斗", "船库来客")):
        again = _ctx(room, text)
        assert _start(again, enemy)["duplicate"]
    monkeypatch.setattr(dice, "_should_wait_for_player", lambda *_: pytest.fail("second roll"))
    for player in ("Luc Dubois", "user2"):
        assert _tool(again, "0/1D6", name=player, source="深潜者", event_id="deepone_mainst_271")["duplicate"]
    assert load_room_state(room)["combat"] == saved
    assert all(len(m["character_state"]["san_check_events"]) == 1 for m in again.room_info()["members"][:2])


def test_conflict_never_overwrites_a_split_party(room):
    assert "error" in _start(_ctx(room), players=("Luc Dubois", "白"))
    assert _start(_ctx(room), players=("白",))["active"]
    original = load_room_state(room)["combat"]
    ctx = _ctx(room, "继续接下来地区的战斗")
    assert "error" in _tool(ctx, "0/1d6", source="深潜者", event_id="street")
    assert "error" in _start(ctx)
    assert load_room_state(room)["combat"] == original


def test_split_actor_moved_after_start(room):
    assert _start(_ctx(room))["active"]
    def move(state):
        state["narrative"]["party_locations"].update({"card-1": "beach", "2": "beach"})
    mutate_room_state(room, move)
    assert "error" in _tool(_ctx(room), "1/1", source="深潜者")
    assert "error" in _start(_ctx(room))


def test_same_source_distinct_events_and_combat_sync(room):
    first = _ctx(room)
    assert _start(first)["active"]
    assert _tool(first, "1/1", source="深潜者", event_id="first")["current_san"] == 49
    assert _tool(_ctx(room), "1/1", source="深潜者", event_id="retold")["duplicate"]
    assert _tool(_ctx(room), "1/1", name="林", source="深潜者", event_id="first")["current_san"] == 49
    assert _tool(_ctx(room, "目击另一件事"), "1/1", source="深潜者", event_id="second")["current_san"] == 48
    assert _tool(_ctx(room), "1/1", source="另一来源", event_id="third")["current_san"] == 47
    assert not combat.end_combat({}, _ctx(room, "结束战斗"))["active"]
    assert first.room_info()["members"][0]["character_state"]["current_san"] == 47
    assert _start(_ctx(room))["active"]
    assert _tool(_ctx(room), "1/1", source="深潜者", event_id="new")["current_san"] == 46


def test_concurrent_kp_starts_keep_one_initiative(room):
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: _start(_ctx(room)), range(2)))
    assert sum(bool(r.get("duplicate")) for r in results) == 1


def test_same_species_in_new_encounter_without_explicit_event(room):
    for san in (49, 48):
        assert _start(_ctx(room))["active"]
        assert _tool(_ctx(room), "1/1", source="深潜者")["current_san"] == san
        assert _tool(_ctx(room), "1/1", source="深潜者")["duplicate"]
        assert not combat.end_combat({}, _ctx(room, "结束战斗"))["active"]


def test_explicit_restart_and_manual_end_preserved(room):
    assert _start(_ctx(room))["active"]
    old_id = load_room_state(room)["combat"]["id"]
    restarted = _start(_ctx(room, "重开战斗，所有调查员都加入"), players=("user1", "林", "白"))
    assert restarted["active"] and not restarted.get("duplicate")
    assert load_room_state(room)["combat"]["id"] != old_id
    assert not combat.end_combat({}, _ctx(room, "手动结束战斗"))["active"]


def test_kp_stat_blocks_for_six_players_use_real_cards_and_attack(tmp_path, monkeypatch):
    members = [_investigator(i, f"调查员{i}") for i in range(1, 7)]
    for i, member in enumerate(members, 1):
        member["character_card"]["attributes"]["DEX"] = 60 + i
        member["character_state"].update(current_hp=7, max_hp=10)
    path = _room_dir(tmp_path, {"id": "r-1", "members": members})
    ctx = _ctx(path, "手动重开战斗")
    players = [{"name": f"user{i}" if i % 2 else f"调查员{i}", "is_npc": False, "side": "player",
                "dex": 80, "hp": 11, "max_hp": 12} for i in range(1, 7)]
    players[1].pop("is_npc")
    players[2].pop("side")
    enemy = {"is_npc": True, "name": "船库来客", "side": "npc", "dex": 40, "hp": 18}
    result = combat.start_combat({"participants": [*players, enemy]}, ctx)
    assert result["active"]
    rows = load_room_state(path)["combat"]["combatants"]
    for i in range(1, 7):
        row = rows[f"调查员{i}"]
        assert row["is_player"] and row["user_id"] == i and row["character_card_id"] == f"card-{i}"
        assert (row["dex"], row["hp"], row["max_hp"]) == (60 + i, 7, 10)
    assert not rows["船库来客"]["is_player"] and rows["船库来客"]["user_id"] is None
    monkeypatch.setattr(combat, "_roller", lambda _: 1)
    outcome = combat.attack_combatant({"attacker": "user6", "target": "船库来客", "defense": "none"}, ctx)
    assert "error" not in outcome and outcome.get("summary")


@pytest.mark.parametrize("players", [
    ["user1", "Luc Dubois"], ["Luc"], [{"name": "陌生人", "is_npc": False, "hp": 20}],
    [{"name": "user1", "player_name": "林", "side": "player"}],
    [{"name": "user1", "is_npc": True, "is_player": True}], [{"side": "player", "hp": 20}],
    ["user1", {"name": "Luc Dubois", "is_npc": True, "hp": 20}],
])
def test_bad_participant_never_replaces_active_combat(room, players):
    assert _start(_ctx(room))["active"]
    active = load_room_state(room)["combat"]
    assert "error" in _start(_ctx(room, "重新开始战斗"), players=players)
    assert load_room_state(room)["combat"] == active


def test_ambiguous_or_unbound_card_refused(tmp_path):
    members = [_investigator(1, "同名"), _investigator(2, "同名"), _investigator(3, "无卡")]
    members[2].pop("character_card")
    ctx = _ctx(_room_dir(tmp_path, {"members": members}), "开战")
    for name in ("同名", "user3"):
        assert "error" in _start(ctx, players=[{"name": name, "is_npc": False, "hp": 12}])


def test_late_join_honors_explicit_player_and_ally_npc(room):
    ctx = _ctx(room)
    assert _start(ctx, players=("user1",))["active"]
    ally = {"name": "支援人员", "hp": 8, "side": "player", "is_npc": True}
    assert combat.join_combat({"participant": ally}, ctx)["active"]
    actor = {"player_name": "user2", "hp": 99, "side": "player", "is_npc": False}
    assert combat.join_combat({"participant": actor}, ctx)["active"]
    rows = load_room_state(room)["combat"]["combatants"]
    assert not rows["支援人员"]["is_player"]
    assert rows["林"]["user_id"] == 2 and rows["林"]["hp"] != 99
    assert "error" in combat.join_combat({"participant": "林"}, ctx)


def test_dead_investigators_cannot_start_an_empty_battle(tmp_path, monkeypatch):
    members = [_investigator(), _investigator(2, "林")]
    members[0]["character_state"]["dead"] = True
    members[1]["character_card"]["status"]["dead"] = True
    ctx = _ctx(_room_dir(tmp_path, {"members": members}), "重新开战")
    monkeypatch.setattr(combat, "_roller", lambda *_: pytest.fail("rolled initiative before validation"))
    assert "均已死亡" in _start(ctx)["error"]
    assert not combat._load_combat(ctx)


def test_dead_highest_dex_stays_visible_and_does_not_act(tmp_path):
    members = [_investigator(), _investigator(2, "林")]
    members[0]["character_state"]["dead"] = True
    members[0]["character_card"]["attributes"]["DEX"] = 95
    ctx = _ctx(_room_dir(tmp_path, {"members": members}), "开战")
    result = _start(ctx)
    assert result["current"] == "林"
    assert result["order"][-1]["status"] == "dead"
    assert combat._load_combat(ctx)["combatants"]["Luc Dubois"]["initiative"] == 0


def test_npc_only_simulation_can_still_use_both_sides(tmp_path):
    ctx = _ctx(_room_dir(tmp_path, {"members": []}), "开战")
    result = combat.start_combat({"participants": [
        {"name": "甲", "side": "player", "hp": 12},
        {"name": "乙", "side": "enemy", "hp": 10},
    ]}, ctx)
    assert result["active"]
    assert not any(row["is_player"] for row in result["order"])


@pytest.mark.parametrize("cancel", [True, False])
def test_combat_san_wait_only_mirrors_confirmed_roll(room, cancel, monkeypatch):
    from trpg_server.agents import player_roll

    ctx = _ctx(room)
    assert _start(ctx)["active"]
    monkeypatch.setattr(dice, "_should_wait_for_visual_roll", lambda *a: True)
    def wait(context, plan, resolver, *, face_resolver, **kwargs):
        result = face_resolver([1, 0])
        assert load_room_state(room)["combat"]["combatants"]["Luc Dubois"]["san"] == 50
        return {"cancelled": True} if cancel else result
    monkeypatch.setattr(player_roll, "wait_for_player_roll", wait)
    _tool(ctx, "1/1", source="深潜者")
    assert load_room_state(room)["combat"]["combatants"]["Luc Dubois"]["san"] == (50 if cancel else 49)
