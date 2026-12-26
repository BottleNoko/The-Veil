"""Replay checks from a multiplayer session via the actual KP tool handler."""
from concurrent.futures import ThreadPoolExecutor

import pytest

from test_coc7_audit_fixes import _card, _context, _member, _room_dir
from trpg_server.agents.context import AgentRequestContext
from trpg_server.agents.tools import dice


@pytest.fixture(autouse=True)
def offline_dice(monkeypatch):
    # Other suites can leave a socket broadcaster registered in the same process.
    monkeypatch.setattr(dice, "_player_online", lambda *_: False)


def _investigator(uid=1, name="Luc Dubois"):
    card = _card(f"card-{uid}", name=name, san=50, maxSan=99,
                 skills=[{"name": "历史", "value": 72}])
    return _member(card, {"current_san": 50, "max_san": 99}, user_id=uid, username=f"user{uid}")


def _tool(context, expression, name="Luc", **kwargs):
    return dice.ROLL_SANITY_CHECK_TOOL.handler(
        {"player_name": name, "san_change": expression, **kwargs}, context,
    )


@pytest.mark.parametrize("expr,roll,loss", [
    ("1/1d4", 54, 3), ("1d3/0", 49, 3), ("-1", 70, 1), ("1", 12, 0),
    ("0／1D4", 88, 3), ("+2/-1", 20, -2), ("0/1d4", 100, 4),
])
def test_kp_uses_loss_by_default(monkeypatch, expr, roll, loss):
    member = _investigator()
    ctx = _context(None, {"members": [member]})
    monkeypatch.setattr(dice, "_percentile_roll", lambda *a: (roll, [roll]))
    monkeypatch.setattr(dice.random, "randint", lambda a, b: 3)
    result = _tool(ctx, expr)
    assert result["change"] == -loss
    assert result["current_san"] == 50 - loss == member["character_state"]["current_san"]


@pytest.mark.parametrize("expr", ["", "0/", "/1", "0/1/2", "1/0d4", "1/1d1", "1/101d6", "1/1d9999", "+1", "xx/0"])
def test_both_branches_validated_before_throw(monkeypatch, expr):
    member = _investigator()
    ctx = _context(None, {"members": [member]})
    monkeypatch.setattr(dice, "_should_wait_for_visual_roll", lambda *a: pytest.fail("queued"))
    assert "error" in _tool(ctx, expr)
    assert member["character_state"] == {"current_san": 50, "max_san": 99}


def test_incident_kept_per_investigator_across_retries(tmp_path):
    room = _room_dir(tmp_path, {"members": [_investigator(), _investigator(2, "沈知还")]})
    def trigger(name="Luc", incident="空袭-1"):
        ctx = AgentRequestContext(room_dir=room, room_id="r-1")
        return _tool(ctx, "1/1", name, source="半转化体与异常空袭", event_id=incident)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(trigger, ["Luc", "user1"]))
    assert sorted(res["change"] for res in results) == [-1, 0]
    assert trigger("Luc Dubois")["duplicate"]
    assert trigger("沈知还")["current_san"] == 49
    assert trigger(incident="空袭-2")["current_san"] == 48


def test_source_fallback_respects_day_and_cancellation(monkeypatch):
    from trpg_server.agents import player_roll

    ctx = _context(None, {"members": [_investigator()], "game_day": 1})
    monkeypatch.setattr(dice, "_should_wait_for_player", lambda *a: True)
    monkeypatch.setattr(player_roll, "wait_for_player_roll", lambda *a, **kw: {"cancelled": True})
    assert _tool(ctx, "1/1", source="怪物")["cancelled"]
    monkeypatch.setattr(dice, "_should_wait_for_player", lambda *a: False)
    assert _tool(ctx, "1/1", source="怪物")["current_san"] == 49
    assert _tool(ctx, "2/2", source="怪物")["duplicate"]
    ctx.room_info()["game_day"] = 2
    assert _tool(ctx, "1/1", source="怪物")["current_san"] == 48


def test_first_name_and_history_alias():
    members = [_investigator()]
    ctx = _context(None, {"members": members})
    args = {"player_name": "Luc", "skill": "历史学"}
    assert dice.roll_room_check(args, ctx, faces=[1, 3])["target"] == 72
    assert dice._find_member("Lu", ctx) is None
    members.append(_investigator(2, "Luc Moreau"))
    assert dice._find_member("Luc", ctx) is None
    assert "error" in _tool(ctx, "1/1")
    assert dice._find_member("Luc Dubois", ctx) is members[0]
    members[1]["is_active"] = False
    assert dice._find_member("Luc", ctx) is members[0]


@pytest.mark.parametrize("cancel", [True, False])
def test_player_reroll_commits_only_confirmed_result(monkeypatch, tmp_path, cancel):
    from trpg_server.agents import player_roll

    room = _room_dir(tmp_path, {"members": [_investigator()]})
    ctx = AgentRequestContext(room_dir=room, room_id="r-1")
    monkeypatch.setattr(dice, "_should_wait_for_visual_roll", lambda *a: True)
    def wait(context, plan, resolver, *, face_resolver, **kwargs):
        assert face_resolver([8, 0])["current_san"] == 48
        reroll = face_resolver([1, 0])
        assert reroll["current_san"] == 49
        assert ctx.room_info()["members"][0]["character_state"]["current_san"] == 50
        return {"cancelled": True} if cancel else reroll
    monkeypatch.setattr(player_roll, "wait_for_player_roll", wait)
    _tool(ctx, "1/2", source="空袭")
    state = ctx.room_info()["members"][0]["character_state"]
    assert state["current_san"] == (50 if cancel else 49)
    assert len(state.get("san_check_events", [])) == (0 if cancel else 1)


def test_game_clock_separates_same_source_on_different_days():
    ctx = _context(None, {"members": [_investigator()], "house_rules": {"coc7_game_clock": True},
                          "game_clock": {"current": "1925-01-01 09:00:00"}})
    assert _tool(ctx, "1/1", source="怪物")["current_san"] == 49
    assert _tool(ctx, "1/1", source="怪物")["duplicate"]
    ctx.room_info()["game_clock"]["current"] = "1925-01-02 09:00:00"
    assert _tool(ctx, "1/1", source="怪物")["current_san"] == 48


def test_no_source_replayed_only_within_same_ai_request(tmp_path):
    room = _room_dir(tmp_path, {"members": [_investigator()]})
    ctx = AgentRequestContext(room_dir=room, room_id="r-1")
    assert _tool(ctx, "1/1")["current_san"] == 49
    assert _tool(ctx, "1/1")["duplicate"]
    new = AgentRequestContext(room_dir=room, room_id="r-1")
    assert _tool(new, "1/1")["current_san"] == 48
