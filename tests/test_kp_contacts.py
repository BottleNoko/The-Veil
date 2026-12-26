"""Per-investigator, per-room NPC names for the private KP roster."""
from copy import deepcopy

import pytest

from test_map_sightings import play, street
from test_post_office_travel import ctx
from trpg_server.agents import kp_continuity, scene_travel
from trpg_server.agents.kp_contacts import contacts
from trpg_server.agents.kp_dialogue import Dialogue


def _dialogue(rt, cp, uid=1):
    d = Dialogue(rt, uid, [{"role": "assistant", "dialogue_state": cp}])
    actor = scene_travel.party_keys(rt.room_info, rt.narrative).get(str(uid))
    d.bind_scene({"scene_actor": actor, "scene_detail": d.details.get(actor, [None, ""])[1]})
    return d


def test_names_only_from_this_investigator_and_no_mutation(street):
    cp = play(street, "佩斯利点头。马丁站在墙边。跟踪者走近。幕后人抬起头。")
    before = deepcopy((street.narrative, cp))
    for uid in (1, 2):
        assert contacts(street, _dialogue(street, cp, uid), "102", "") == (["佩斯利", "马丁"], [])
    assert contacts(street, _dialogue(street, cp, 3), "104", "") == ([], [])
    assert contacts(street, _dialogue(street, cp, 99), "102", "") == ([], [])
    assert (street.narrative, cp) == before


def test_no_default_cast_or_mentions_and_confirmed_interlocutor(street):
    cp = play(street, "店员的照片挂在墙上。")
    d = _dialogue(street, cp)
    assert contacts(street, d, "102", "") == ([], [])
    assert not kp_continuity.inquiry_guard("对店员说，你好。", street, 1, d)
    assert contacts(street, d, "102", "") == (["店员"], [])


@pytest.mark.parametrize("change", [
    {"location": "104"}, {"status": "离场"}, {"status": "失踪"}, {"visible": False}, {"alive": False},
])
def test_current_state_invalidates_old_sightings_without_disclosing_destination(street, change):
    cp = play(street, "佩斯利点头。")
    street.narrative["npc_state"]["masked"].update(change)
    assert contacts(street, _dialogue(street, cp), "102", "") == ([], ["佩斯利"])


def test_fled_then_returned_and_rebound_character(street):
    cp = play(street, "马丁突然跑开了。")
    assert contacts(street, _dialogue(street, cp), "102", "") == ([], ["马丁"])
    cp = play(street, "马丁走回来。", cp)
    assert contacts(street, _dialogue(street, cp), "102", "") == (["马丁"], [])
    street.room_info["members"][0]["character_card"]["id"] = "replaced"
    assert contacts(street, _dialogue(street, cp), "102", "") == ([], [])
    street.room_info["members"][1].pop("character_card")
    assert contacts(street, _dialogue(street, cp, 2), "102", "") == ([], [])


def test_subroom_separation_and_legacy_checkpoint(street):
    cp = {"scenario": "s1", "details": {"甲": ["102", "夹道"], "2": ["102", "夹道"]},
          "people": [{"name": "马丁", "place": "102"}]}
    assert contacts(street, _dialogue(street, cp), "102", "夹道") == (["马丁"], [])
    cp["details"]["2"][1] = "墙角"
    assert contacts(street, _dialogue(street, cp, 2), "102", "墙角") == ([], [])
    cp = play(street, "马丁抬起头。", cp)
    assert contacts(street, _dialogue(street, cp, 2), "102", "墙角") == ([], [])
    assert contacts(street, _dialogue(street, cp), "102", "夹道") == (["马丁"], [])
    cp["details"]["甲"][1] = "拐角"
    assert contacts(street, _dialogue(street, cp), "102", "拐角") == ([], ["马丁"])


def test_stale_scenario_and_ambiguous_alias_do_not_create_people(street):
    cp = play(street, "佩斯利抬起头。")
    rows = cp["sightings"]["1"]["rows"]
    rows.extend([dict(rows[0], key="clerk"), dict(rows[0], key="secret", name="幕后人")])
    assert contacts(street, _dialogue(street, cp), "102", "") == ([], [])
    assert contacts(street, _dialogue(street, dict(cp, epoch="old")), "102", "") == ([], [])
    assert contacts(street, _dialogue(street, dict(cp, scenario="old")), "102", "") == ([], [])


def test_only_moved_companion_is_present_before_new_map_turn(street, ctx):
    cp = play(street, "佩斯利抬眼望向你。马丁把本子合上。")
    street.update_npc_state("masked", {"location": "102", "following": "甲"})
    history = [{"role": "assistant", "dialogue_state": cp}]
    rt = scene_travel.prepare_trip(ctx, "去邮局", history=history)
    d = Dialogue(rt, 1, history)
    d.bind_scene(ctx.tool_state)
    assert contacts(rt, d, "105", "") == (["佩斯利"], ["马丁"])
