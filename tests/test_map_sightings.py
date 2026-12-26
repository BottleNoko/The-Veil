"""A public map is a PC's memory, never a view of every NPC in the room graph."""
import json
from copy import deepcopy

import pytest

from test_dialogue_turn import dialogue
from test_hint_guard import _reset_response_caches
from test_kp_reply_quotes import room
from test_post_office_travel import ctx, _town
from trpg_server.agents import kp_continuity as kp, map_sightings as sightings, scene_travel
from trpg_server.agents.kp_dialogue import Dialogue
from trpg_server.agents.narrative.model import NarrativeNode
from trpg_server.agents.narrative.runtime import NarrativeRuntime
from trpg_server.agents.narrative.store import save_bundle
from trpg_server.agents.narrative.state_store import save_narrative_state


@pytest.fixture
def street(ctx):
    town = _town()
    town.nodes.extend([
        NarrativeNode(id="masked", kind="npc", visibility="hidden", title="佩斯利·刘易斯", aliases=["佩斯利"],
                      reveal_when={"flag": "met"}),
        NarrativeNode(id="clerk", kind="npc", title="店员", parent="102"),
        NarrativeNode(id="invisible", kind="npc", visibility="hidden", title="跟踪者"),
        NarrativeNode(id="secret", kind="npc", visibility="kp_only", title="幕后人"),
        NarrativeNode(id="secret-room", kind="location", visibility="hidden", title="地下密室"),
    ])
    save_bundle(ctx.scenarios_dir/"s1", town)
    save_narrative_state(ctx.room_dir, {
        "location": "102", "party_locations": {"甲": "102", "2": "102", "3": "104"}, "party_split": True,
        "npc_state": {"masked": {"visible": True, "location": "102"},
                      "secret": {"visible": True, "location": "102"}},
    })
    return NarrativeRuntime.load(ctx)


def play(rt, line, prior=None, *, uid=1, request="我看看。"):
    d = Dialogue(rt, uid, [{"role": "assistant", "dialogue_state": prior}])
    actor = scene_travel.party_keys(rt.room_info, rt.narrative)[str(uid)]
    spot = d.details.get(actor)
    d.bind_scene({"scene_actor": actor, "scene_detail": spot[1] if spot else ""})
    d.observe(request, line)
    rt.narrative["clock"]["turn"] += 1
    sightings.observe_turn(d, request, line)
    return d.checkpoint()


def view(rt, cp, uid=1):
    return sightings.visible(rt, uid, cp)


def test_previous_save_recovers_only_confirmed_people_without_script_identity(street):
    point = {"scenario": "s1", "epoch": None, "details": {"甲": ["102", "夹道"], "2": ["102", "夹道"]},
             "people": [{"name": "马丁", "place": "102", "sex": "男"},
                        {"name": "佩斯利", "place": "102", "id": "masked", "at": "102", "sex": "女"}]}
    for uid in (1, 2):
        rows = view(street, point, uid)
        assert {r["name"] for r in rows} == {"马丁", "佩斯利"}
        assert all(r["state"] == "visible" and r["detail"] == "夹道" for r in rows)
        assert all(set(r) == {"id", "state", "name", "location_id", "detail", "direction", "age"} for r in rows)
        assert not any(v in json.dumps(rows, ensure_ascii=False) for v in ("masked", "刘易斯", "invisible", "secret"))
    assert view(street, point, 3) == view(street, point, 99) == []
    assert view(street, dict(point, scenario="other")) == []
    assert view(street, dict(point, epoch="other")) == []


@pytest.mark.parametrize("flee,direction", [
    ("马丁突然跑开了。", ""),
    ("他转身向东逃走。", "向东"),
    ("马丁猛地转身，朝东北跑去。", "向东北"),
    ("马丁站起身来，往西逃跑。", "向西"),
    ("他沿主街向南跑去。", "向南"),
    ("马丁听罢，拔腿就跑。", ""),
])
def test_escape_witnesses_and_lost_track(street, flee, direction):
    start = play(street, "马丁抬起头。他点点头。")
    initial = view(street, start)[0]
    cp = play(street, flee, start)
    assert view(street, cp, 3) == []
    for uid in (1, 2):
        assert view(street, cp, uid) == [dict(initial, state="fleeing", direction=direction)]
        d = Dialogue(street, uid, [{"role":"assistant", "dialogue_state":cp}])
        assert kp.inquiry_guard("对马丁说，你好。", street, uid, d)
        assert not kp.inquiry_guard("向附近的人打听马丁的去向", street, uid, d)
        for line in ("追赶马丁", "侦查马丁的行踪", "向附近的人打听马丁的去向"):
            guide = sightings.guidance(d, line)
            assert "雪中的主街" in guide and direction in guide and "检定" in guide
    state = deepcopy(street.narrative["party_locations"])
    cp = play(street, "墙角只剩脚印。", cp, request="追赶马丁")
    assert view(street, cp) == [dict(initial, state="last_seen", age=1, direction=direction)]
    street.narrative["clock"]["turn"] += 2
    assert view(street, cp)[0]["state"] == "lost"
    cp = play(street, "你又看见马丁站在门前。", cp)
    assert view(street, cp) == [initial]
    assert street.narrative["party_locations"] == state


def test_entry_requires_visible_unambiguous_building(street):
    cp = play(street, "马丁跑进了杜汉姆酒店大堂。")
    row, = view(street, cp)
    assert (row["location_id"], row["detail"], row["state"]) == ("103", "门口", "fleeing")
    cp = play(street, "佩斯利朝东跑去，拐进小巷后消失在街角。", cp)
    row = view(street, cp)[0]
    assert (row["location_id"], row["direction"], row["state"]) == ("102", "向东", "last_seen")
    cp = play(street, "店员钻进地下密室。", cp)
    assert view(street, cp)[0]["location_id"] == "102"
    assert "secret" not in json.dumps(view(street, cp))


def test_walk_to_visible_building_is_not_a_license_to_see_inside(street):
    cp = play(street, "马丁走进了邮局。")
    row, = view(street, cp)
    assert (row["location_id"], row["detail"], row["state"]) == ("105", "门口", "last_seen")
    d = Dialogue(street, 1, [{"role":"assistant","dialogue_state":cp}])
    assert kp.inquiry_guard("问马丁，等等。", street, 1, d)


def test_named_introduction_replaces_anonymous_marker(street):
    cp = play(street, "那女人正举着锤子。")
    assert [r["name"] for r in view(street, cp)] == ["女人"]
    cp = play(street, "她低声说：“佩斯利。佩斯利·刘易斯。”", cp)
    assert [r["name"] for r in view(street, cp)] == ["佩斯利"]
    cp = play(street, "佩斯利抬起头。", cp)
    assert [r["name"] for r in view(street, cp)] == ["佩斯利"]


def test_actual_party_move_carries_only_a_confirmed_companion(street, ctx):
    cp = play(street, "佩斯利抬眼望向你。马丁把本子合上。")
    street.update_npc_state("masked", {"location":"102", "following":"甲"})
    # The same server-side party move used by a real KP turn, with a legacy named actor key.
    previous = [{"role":"assistant", "dialogue_state":cp}]
    rt = scene_travel.prepare_trip(ctx, "去邮局", history=previous)
    assert rt.location_id == "105" and rt.narrative["npc_state"]["masked"]["location"] == "105"
    d = Dialogue(rt,1,previous)
    d.bind_scene(ctx.tool_state)
    d.observe("去邮局", "门里透出一丝暖意。")
    sightings.observe_turn(d, "去邮局", "门里透出一丝暖意。")
    cp = d.checkpoint()
    mine = {r["name"]:(r["state"], r["location_id"]) for r in view(rt,cp,1)}
    other = {r["name"]:(r["state"], r["location_id"]) for r in view(rt,cp,2)}
    assert mine == {"佩斯利":("visible","105"), "马丁":("last_seen","102")}
    assert other == {"佩斯利":("last_seen","102"), "马丁":("visible","102")}
    assert not view(rt,cp,3)


def test_authoritative_npc_move_does_not_disclose_destination(street):
    cp = play(street, "佩斯利抬起头。她笑着点头。")
    old, = view(street, cp)
    street.update_npc_state("masked", {"location": "104"})
    for uid in (1, 2):
        assert view(street, cp, uid) == [dict(old, state="last_seen")]
        d = Dialogue(street,uid,[{"role":"assistant","dialogue_state":cp}])
        assert kp.inquiry_guard("对佩斯利说，等等。", street, uid, d)
        assert "313" not in sightings.guidance(d,"追赶佩斯利")
    assert view(street,cp,3) == []
    cp = play(street, "佩斯利站在窗边。", cp, uid=3)
    assert view(street,cp,3)[0]["location_id"] == "104"
    assert view(street,cp)[0]["location_id"] == "102"
    assert view(street,cp)[0]["state"] == "last_seen"


def test_different_detail_is_not_a_witness_and_changed_card_does_not_inherit(street):
    point = {"scenario":"s1","epoch":None,"details":{"甲":["102","夹道"]}}
    cp = play(street, "马丁站在墙边。", point)
    assert view(street,cp)[0]["detail"] == "夹道"
    assert view(street,cp,2) == []
    cp = play(street,"马丁朝东逃走。",cp)
    assert view(street,cp,2) == []
    street.room_info["members"][0]["character_card"]["id"]="new"
    assert view(street,cp)==[]


@pytest.mark.parametrize("other", ["", "大厅", "二楼办公室"])
def test_unplaced_legacy_npc_is_not_migrated_to_multiple_subrooms(street, other):
    cp = {"scenario": "s1", "details": {"甲": ["102", "档案室"], "2": ["102", other]},
          "people": [{"name": "马丁", "place": "102"}]}
    assert view(street, cp, 1) == view(street, cp, 2) == []
    cp = play(street, "马丁站在桌边。", cp)
    assert [r["detail"] for r in view(street, cp)] == ["档案室"]
    assert view(street, cp, 2) == []
    cp = play(street, "马丁突然跑开了。", cp)
    assert view(street, cp)[0]["state"] == "fleeing"
    assert view(street, cp, 2) == []


def test_explicit_main_location_is_not_an_indoor_subroom(street):
    cp = {"scenario": "s1", "details": {"甲": ["102", "档案室"]},
          "people": [{"name": "马丁", "place": "102", "detail": ""}]}
    assert view(street, cp, 1) == []
    assert [r["name"] for r in view(street, cp, 2)] == ["马丁"]
    cp = play(street, "店员站在门口。", cp, uid=2)
    assert view(street, cp, 1) == []
    assert {r["name"] for r in view(street, cp, 2)} == {"马丁", "店员"}


def test_ambiguous_legacy_binding_does_not_grant_another_character_sightings(street):
    cp = play(street, "马丁抬起头。")
    assert view(street, cp)
    street.room_info["members"].append({"user_id": 7, "character_card": {"name": "甲"}})
    assert view(street, cp, 1) == view(street, cp, 7) == []
    assert [r["name"] for r in view(street, cp, 2)] == ["马丁"]


def test_only_a_witnessed_alley_departure_can_be_reacquired_on_follow(street):
    from trpg_server.agents.kp_contacts import contacts

    cp = play(street, "马丁站在街边。佩斯利把手里的传单对折，转身走进报社后面的夹道。")
    cp["people"].append({"name": "陌生人", "place": "102", "detail": "夹道"})
    before = deepcopy(cp)
    assert [(r["name"], r["state"], r["detail"]) for r in view(street, cp)] == [
        ("佩斯利", "last_seen", "夹道"), ("马丁", "visible", "")]
    assert not view(street, cp, 3)
    d = Dialogue(street, 1, [{"role": "assistant", "dialogue_state": cp}])
    d.bind_scene({"scene_actor": "甲", "scene_party": ["甲"], "follow_detail": "夹道", "scene_detail": "夹道"})
    assert contacts(street, d, "102", "夹道") == (["佩斯利"], ["马丁"])
    assert cp == before
    d.observe("跟过去", "脚下有些湿滑。")
    sightings.observe_turn(d, "跟过去", "脚下有些湿滑。")
    after = d.checkpoint()
    assert [(r["name"], r["state"]) for r in view(street, after)] == [
        ("佩斯利", "visible"), ("马丁", "last_seen")]
    assert view(street, after, 2) == view(street, cp, 2)
    assert "local_move" not in json.dumps(view(street, after, 2))


@pytest.mark.parametrize("reason", ["old", "card", "moved", "gone", "no_follow"])
def test_alley_witness_does_not_override_newer_evidence(street, reason):
    cp = play(street, "佩斯利走进报社后面的夹道。")
    assert view(street, cp)[0]["state"] == "last_seen"
    if reason == "old":
        street.narrative["clock"]["turn"] += 3
    elif reason == "card":
        street.room_info["members"][0]["character_card"]["id"] = "new"
    elif reason == "moved":
        street.narrative["npc_state"]["masked"]["location"] = "104"
    elif reason == "gone":
        cp["people"][0]["gone"] = True
    else:
        cp["details"] = {"甲": ["102", "夹道"]}
    d = Dialogue(street, 1, [{"role": "assistant", "dialogue_state": cp}])
    d.bind_scene({"scene_actor": "甲", "scene_party": ["甲"], "scene_detail": "夹道",
                  "follow_detail": "夹道" if reason != "no_follow" else ""})
    assert not any(r["state"] == "visible" for r in view(street, d.checkpoint()))


@pytest.mark.parametrize("line", [
    "转述一下：佩斯利走远了。", "照片上有一位女人举着锤子。", "马丁并没有逃跑。", "佩斯利想逃跑。",
    "电话那头，马丁向东跑开了。", "如果马丁逃走，你会怎么办？", "跟踪者站在门口。幕后人抬起手。",
    "“马丁向东跑去。”", "佩斯利的画像挂在门口。", "你听说马丁逃走了。",
])
def test_no_hearsay_negation_player_input_or_hidden_identity(street, line):
    cp = play(street,line,request="马丁就在面前转身跑开。")
    assert view(street,cp) == []


def test_tagged_speech_cannot_claim_another_person_has_departed(street):
    cp = play(street, "【NPC:店员】我曾经看到她。佩斯利向东跑去。")
    assert [p["name"] for p in view(street,cp)] == ["店员"]


@pytest.mark.parametrize("text", ["追赶马丁", "向附近的人打听马丁的去向", "侦查马丁的行踪"])
def test_real_chat_escape_and_search_prompt(dialogue, text):
    dialogue.turn("我看看门口。", "马丁站在门边。")
    dialogue.turn("我叫住他。", "马丁突然往东跑开了，转过拐角消失在视线中。")
    dialogue.turn("对马丁说，等等。")
    dialogue.turn(text, "地上留下两行清晰的足迹。")
    prompt = "\n".join(m["content"] for m in dialogue.calls[-1] if m["role"] == "system")
    assert "马丁最后目击" in prompt and "向东" in prompt and "检定" in prompt
    assert "sightings" not in json.dumps(dialogue.calls, ensure_ascii=False)
    dialogue.turn("我走近几步。", "你又看见马丁站在门口。")
    dialogue.turn("对马丁说，等等。", "马丁停住脚步。")
