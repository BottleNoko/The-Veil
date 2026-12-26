"""Mixed legacy scene files / narrative graph: player can see a handout only after its gate."""
import json
from dataclasses import replace

import pytest

from trpg_server.agents import scene_handouts
from trpg_server.agents.context import AgentRequestContext
from trpg_server.agents.narrative.model import NarrativeBundle, NarrativeNode
from trpg_server.agents.narrative.runtime import NarrativeRuntime
from trpg_server.agents.narrative.state_store import save_narrative_state
from trpg_server.agents.narrative.store import save_bundle
from trpg_server.agents.tools.narrative_triggers import list_available, request_trigger
from trpg_server.props.policy import filter_messages


def room(tmp_path, *, location="101", other=None, graph=None, **changes):
    scenario_dir = tmp_path / "scenarios" / "s1"
    assets = scenario_dir / "trigger-content"
    assets.mkdir(parents=True)
    (assets / "page.jpg").write_bytes(b"test image")
    item = {"id": "A04", "keyword": "寻人启事", "display_name": "传单",
            "content_mode": "image", "asset_path": "trigger-content/page.jpg", "asset_name": "page.jpg",
            "condition": "在镇口、超市或警局实际阅读传单时。", "visibility": "player_visible",
            "repeatable": False, **changes}
    module = {"module_type": "scene", "title": "镇口", "scene_id": 101, "id": "101",
              "content": "栏杆", "triggers": [item]}
    (scenario_dir / "scenario.json").write_text(json.dumps({
        "id": "s1", "title": "镇口", "modules": [module],
    }), encoding="utf-8")
    save_bundle(scenario_dir, NarrativeBundle(scenario_id="s1", triggers=graph or [], nodes=[
        NarrativeNode(id="101", kind="location", title="镇口"),
        NarrativeNode(id="102", kind="location", title="海岸"),
        NarrativeNode(id="103", kind="location", title="镇警局", aliases=["警局"]),
    ]))
    folder = tmp_path / "room"
    folder.mkdir()
    members = [{"user_id": uid, "username": f"user{uid}", "is_active": True,
                "character_card": {"id": pc, "name": f"调查员{uid}"}} for uid, pc in [(1, "a"), (2, "b")]]
    (folder / "info.json").write_text(json.dumps({"scenario_id": "s1", "id": "abc", "members": members}))
    state = {"location": location, "clock": {"turn": 2}, "party_split": bool(other),
             "party_locations": {"a": other or location, "b": location}}
    save_narrative_state(folder, state)
    return AgentRequestContext(room_id="abc", room_dir=folder, scenarios_dir=scenario_dir.parent, user_id=1,
                               tool_state={"scene_actor": "a", "graph_enabled": True})


REQ = {"trigger_id": "A04", "condition_met": True}


@pytest.mark.parametrize("location", ["101", "103"])
def test_readable_at_either_authorized_site_and_only_once(tmp_path, location):
    c = room(tmp_path, location=location)
    assert list_available({}, c)["triggers"] == [{"label": "传单", "trigger_id": "A04", "binding": "scene"}]
    preview = scene_handouts.directive(NarrativeRuntime.load(c), c)
    assert "A04" in preview and "page.jpg" not in preview
    result = request_trigger(REQ, c)
    assert result["triggered"]
    message, = result.pop("direct_messages")
    assert message["metadata"]["asset_url"].endswith("/trigger-content/page.jpg")
    assert "trigger_condition" not in message["metadata"]
    assert message["metadata"]["scene_handout"] is True
    assert message["metadata"]["revealed_to"] == [1]
    assert "page.jpg" not in str(result)
    assert not request_trigger(REQ, c)["triggered"]
    assert not list_available({}, c)["triggers"]
    assert c.room_state()["narrative"]["trigger_fires"]["A04"]["count"] == 1


@pytest.mark.parametrize("changes", [
    {"visibility": "kp_only"}, {"enabled": False}, {"spoiler_level": 4}, {"condition": ""},
    {"asset_path": "trigger-content/missing.jpg"}, {"location": "102"}, {"other": "102"},
    {"condition": "侦查检定成功才可看"}, {"condition": "只限警局查验", "location": "102"}
])
def test_no_release_when_forbidden(tmp_path, changes):
    c = room(tmp_path, **changes)
    assert not request_trigger({**REQ, "pc": "b", "action_text": "已经到镇口了"}, c)["triggered"]
    assert not c.room_state()["narrative"].get("trigger_fires")


def test_denied_graph_binding_not_overridden_by_scene(tmp_path):
    c = room(tmp_path, graph=[{"id": "A04", "label": "传单", "enabled": False,
                              "binding": {"kind": "manual"}, "content": "不可查看"}])
    assert not request_trigger(REQ, c)["triggered"]


def test_split_party_and_non_boolean_gate(tmp_path):
    c = room(tmp_path, location="102", other="101")
    for flag in (False, "false", None):
        assert not request_trigger({**REQ, "condition_met": flag}, c)["triggered"]
    assert request_trigger(REQ, c)["triggered"]
    unscoped = AgentRequestContext(room_dir=c.room_dir)
    assert unscoped.room_state()["narrative"]["location"] == "102"


@pytest.mark.parametrize("second_site", ["101", "103"])
def test_each_investigator_gets_their_own_copy_once(tmp_path, second_site):
    first = room(tmp_path, location=second_site, other="101" if second_site == "103" else None)
    second = replace(first, user_id=2, tool_state={"scene_actor": "b", "graph_enabled": True})
    # Neither a forged pc nor the rest of a joint group is a recipient.
    first.tool_state["joint_members"] = ["1", "2"]
    first_message, = request_trigger({**REQ, "pc": "b"}, first)["direct_messages"]
    assert not filter_messages([first_message], 2)
    assert not list_available({}, first)["triggers"]
    assert list_available({}, second)["triggers"]
    assert "本人已收" in scene_handouts.directive(NarrativeRuntime.load(first), first)
    assert "本人已收" not in scene_handouts.directive(NarrativeRuntime.load(second), second)
    second_message, = request_trigger(REQ, second)["direct_messages"]
    assert second_message["metadata"]["revealed_to"] == [2]
    assert not filter_messages([second_message], 1)
    assert not request_trigger(REQ, second)["triggered"]
    assert not request_trigger(REQ, first)["triggered"]
    fires = first.room_state()["narrative"]["trigger_fires"]["A04"]
    assert fires["count"] == 2 and fires["pcs"] == ["a", "b"]


def test_old_global_fire_stays_spent(tmp_path):
    c = room(tmp_path)
    state = c.room_state()["narrative"]
    state["trigger_fires"] = {"A04": {"count": 1}}
    save_narrative_state(c.room_dir, state)
    assert not list_available({}, c)["triggers"]
    assert not request_trigger(REQ, c)["triggered"]


def test_repeatable_handout_keeps_its_recipient(tmp_path):
    c = room(tmp_path, repeatable=True)
    for _ in range(2):
        message, = request_trigger(REQ, c)["direct_messages"]
        assert message["metadata"]["revealed_to"] == [1]


@pytest.mark.parametrize("changes", [
    {"is_active": False}, {"character_card": None}, {"character_card_paused": True},
    {"control_mode": "ai"}, {"room_role": "spectator"}, {"role": "OBSERVER"}, {"kp_seat": "primary"},
])
def test_no_release_without_current_player_card(tmp_path, changes):
    c = room(tmp_path)
    path = c.room_dir / "info.json"
    info = json.loads(path.read_text())
    info["members"][0].update(changes)
    path.write_text(json.dumps(info))
    assert not list_available({}, c)["triggers"]
    assert not request_trigger(REQ, c)["triggered"]
    assert not c.room_state()["narrative"].get("trigger_fires")


@pytest.mark.parametrize("changes", [{"scene_actor": "b"}, {"unassigned_actor": True}, {"travel_block": "位置不明"}])
def test_no_release_on_unresolved_actor(tmp_path, changes):
    c = room(tmp_path)
    c.tool_state.update(changes)
    assert not request_trigger(REQ, c)["triggered"]
    assert not c.room_state()["narrative"].get("trigger_fires")


@pytest.mark.parametrize("condition", ["侦查检定成功才可看", "侦察成功才可看", "侦查成功才可看"])
def test_only_readers_own_matching_roll_opens_handout(tmp_path, condition):
    c = room(tmp_path, condition=condition)
    success = {"name": "侦查", "roll": 12, "success": True}
    row = {"roller": "uid:1", "label": "侦察", "tool": "check.roll_room_check", "outcome": success}
    assert not request_trigger(REQ, c)["triggered"]
    c.tool_state["last_check"] = success
    for checks in ([], [dict(row, roller="uid:2")], [dict(row, outcome=dict(success, success=False))],
                   [dict(row, label="聆听", outcome=dict(success, name="聆听"))],
                   [dict(row, outcome=dict(success, roll=None))]):
        c.tool_state["rolled_checks"] = checks
        assert not request_trigger(REQ, c)["triggered"]
    assert not c.room_state()["narrative"].get("trigger_fires")
    c.tool_state["rolled_checks"] = [row]
    assert request_trigger(REQ, c)["triggered"]


@pytest.mark.parametrize("roller, delivered", [("调查员1", True), ("调查员2", False)])
def test_real_room_roll_then_handout_uses_authenticated_reader(tmp_path, monkeypatch, roller, delivered):
    from test_kp_roll_once import Script
    from trpg_server.agents.profiles import AgentProfile
    from trpg_server.agents.runtime import run_agent_completion
    from trpg_server.agents.tools import dice
    from trpg_server.agents.tools.base import ToolRegistry
    from trpg_server.agents.tools.narrative_triggers import REQUEST_TRIGGER_TOOL

    c = room(tmp_path, condition="侦查成功才可看")
    path = c.room_dir / "info.json"
    info = json.loads(path.read_text())
    for member in info["members"]:
        member["character_card"].update(rulesetId="coc7", skills=[{"name": "侦察", "value": 75}])
    path.write_text(json.dumps(info))
    monkeypatch.setattr(dice, "_player_online", lambda uid: False)
    monkeypatch.setattr(dice.random, "randint", lambda low, high: 1)
    tools = [dice.ROLL_ROOM_CHECK_TOOL, REQUEST_TRIGGER_TOOL]
    script = Script([("check.roll_room_check", {"player_name": roller, "skill": "侦查", "reason": "辨认模糊的传单"})],
                    [("trigger.request", REQ)])
    result = run_agent_completion(
        requester=script, base_payload={"messages": [{"role": "user", "content": "检查传单"}]},
        profile=AgentProfile(id="kp", name="KP", prompt="", tool_names=[t.name for t in tools]),
        registry=ToolRegistry(tools), context=c)
    assert script.replies[0]["success"] is True
    assert script.replies[1]["triggered"] is delivered
    assert bool(result.direct_messages) is delivered
    assert "page.jpg" not in str(script.replies)


@pytest.mark.parametrize("condition", ["考古学成功才给", "侦查和聆听均成功", "侦察困难成功", "侦查失败"])
def test_single_spot_check_cannot_grant_a_different_or_compound_gate(tmp_path, condition):
    c = room(tmp_path, condition=condition)
    c.tool_state["rolled_checks"] = [dict(roller="uid:1", label="侦察", tool="check.roll_room_check",
                                           outcome=dict(name="侦察", roll=12, success=True))]
    assert not request_trigger(REQ, c)["triggered"]
    assert not c.room_state()["narrative"].get("trigger_fires")
