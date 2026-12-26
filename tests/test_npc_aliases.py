"""Role addresses resolved from an observed public scene, including an older checkpoint."""
from copy import deepcopy

import pytest
from test_dialogue_state import street
from test_dialogue_turn import _assert_addressee, dialogue
from test_hint_guard import _reset_response_caches
from test_kp_reply_quotes import room
from trpg_server.agents import kp_agency, kp_continuity as kp
from trpg_server.agents.kp_dialogue import Dialogue, public_aliases
from trpg_server.agents.narrative.model import NarrativeNode

BEACH = ("警车停得远，两名穿外套的人踩着石头下来。走在前面那个你认得——比尔·维林加，他把外套拉链拉到顶。"
         "救护员跪下去按了颈侧，抬头对着对讲机报了一句。比尔·维林加翻开记事本，等你们开口。")


def test_beach_police_sequence_reaches_model_and_preserves_full_name(dialogue):
    dialogue.turn("等警察到了，推进剧情", BEACH)
    dialogue.turn("把之前的故事线告诉警察", "比尔把笔记本摊开。")
    _assert_addressee(dialogue, "比尔·维林加")
    dialogue.turn("跟警察说电子维修店的人有问题", "警官点头。")
    _assert_addressee(dialogue, "比尔·维林加")
    dialogue.turn("跟警察说卢卡斯有问题", "比尔问道：“他原话怎么说的？”")
    _assert_addressee(dialogue, "比尔·维林加")
    dialogue.turn("跟卢卡斯说他有问题")


@pytest.mark.parametrize("word", ["那位警官", "警察", "警员", "比尔", "比尔·维林加", "比尔警官", "警官比尔"])
def test_role_follows_only_matching_job_after_a_focus_change(street, word):
    d = Dialogue(street, 1, [])
    d.observe("", "比尔·维林加带着两名警员走来。")
    d.observe("", "救护员抬起头。")
    restored = Dialogue(street, 1, [{"role": "assistant", "compact": True, "dialogue_state": d.checkpoint()}])
    assert not kp.inquiry_guard(f"跟{word}说老张有问题", street, 1, restored)
    assert restored.selected["name"] == "比尔·维林加"
    assert {"比尔", "警察", "警官", "警员"} <= public_aliases(restored.selected)


@pytest.mark.parametrize("text", ["前台接待员艾玛抬起头。", "艾玛接待员点头。", "【NPC：接待员艾玛】欢迎。"])
def test_receptionist(street, text):
    d = Dialogue(street, 1, [])
    d.observe("", text)
    assert not kp.inquiry_guard("向前台打听老张", street, 1, d)
    assert d.selected["name"] == "艾玛"


def test_ambiguous_officers_not_last_random_person(street):
    d = Dialogue(street, 1, [])
    d.observe("", "警官比尔和警员马丁站在门口。")
    d.observe("", "马丁点头。")
    assert "哪一位" in kp.inquiry_guard("跟警察说有个问题", street, 1, d)
    assert d.selected is None
    assert not kp.inquiry_guard("跟比尔警官说有个问题", street, 1, d)
    assert d.selected["name"] == "比尔"


@pytest.mark.parametrize("visibility", ["public", "hidden"])
def test_job_from_public_cast_label_only_after_a_witnessed_action(street, visibility):
    street.bundle.nodes.append(NarrativeNode(id="bill", kind="npc", title="比尔·维林加（警官）",
                                              visibility=visibility, aliases=["比尔"]))
    street.narrative["npc_state"]["bill"] = {"visible": True, "location": "room_hall"}
    d = Dialogue(street, 1, [])
    assert kp.inquiry_guard("跟警察说有问题", street, 1, d)
    d.observe("", "比尔抬头看向你。")
    assert bool(kp.inquiry_guard("跟警察说有问题", street, 1, d)) == (visibility != "public")
    if visibility == "public":
        assert d.selected["name"] == "比尔"


@pytest.mark.parametrize("location", ["room_hall", "room_cellar"])
def test_scripted_job_does_not_override_a_local_interlocutor(street, location):
    street.bundle.nodes.append(NarrativeNode(id="police", kind="npc", title="警察"))
    street.narrative["npc_state"]["police"] = {"visible": True, "location": location}
    d = Dialogue(street, 1, [])
    d.observe("", BEACH)
    result = kp.inquiry_guard("跟警察说卢卡斯有问题", street, 1, d)
    if location == "room_hall":
        assert "哪一位" in result and d.selected is None
    else:
        assert not result and d.selected["name"] == "比尔·维林加"
        line = "警察点头。"
        text, flags = kp.review(line, "跟警察说卢卡斯有问题", [], street.bundle,
                                street.narrative, "standard", runtime=street, user_id=1, dialogue=d)
        assert text == line and "npc_conflict" not in flags


@pytest.mark.parametrize("prose", [
    "救护员点头。", "救护员说：“比尔警官走来。”", "照片上的比尔警官抬起头。",
    "对讲机里，警官比尔说：“等一下。”", "你回忆起警官比尔。比尔警官点头。",
    "【NPC：救护员】比尔警官点头。", "比尔说：“警察也会来的。”",
    "警车停下了。医生马丁走来。", "警官比尔离开了。", "接待员抬头说话。",
    "警车停下了。走在前面的是医生马丁，他抬起头。", "警官隐名人抬手。", "警官福摩斯点头。",
])
def test_a_role_cannot_be_invented_or_inherited_from_focus(street, prose):
    d = Dialogue(street, 1, [])
    d.observe("我看见比尔警官站在这里。", prose)
    assert kp.inquiry_guard("跟警察说老张有问题", street, 1, d)
    assert d.selected is None


@pytest.mark.parametrize("change", ["detail", "away", "death", "exit", "hide", "checkpoint_epoch"])
def test_state_and_subroom_still_override_public_alias(street, change):
    d = Dialogue(street, 1, [])
    d.observe("", "佩斯利警官抬头。")
    if change == "exit":
        d.observe("", "那位警员转身离开了。")
    cp = d.checkpoint()
    if change == "death":
        street.narrative["npc_state"]["paisley"]["alive"] = False
    if change == "away":
        street.narrative["npc_state"]["paisley"]["location"] = "pier"
    if change == "hide":
        street.narrative["npc_state"]["paisley"]["visible"] = False
    if change == "checkpoint_epoch":
        cp["epoch"] = "old"
    restored = Dialogue(street, 1, [{"role": "assistant", "dialogue_state": cp}])
    if change == "detail":
        restored.bind_scene({"scene_detail": "后门"})
    assert kp.inquiry_guard("跟警察说，请等等", street, 1, restored)
    assert restored.selected is None


def test_legacy_contact_can_gain_a_role_but_no_new_contact_from_history(street):
    cp = {"scenario": "s1", "people": [{"name": "比尔·维林加", "place": "room_hall", "detail": ""}]}
    history = [{"role": "assistant", "dialogue_state": cp, "content": BEACH},
               {"role": "assistant", "dialogue_state": cp, "content": "接待员马丁抬起头。"}]
    original = deepcopy(history)
    d = Dialogue(street, 1, history)
    assert not kp.inquiry_guard("告诉警察视频的事情", street, 1, d)
    assert d.selected["name"] == "比尔·维林加"
    assert [p["name"] for p in d.people] == ["比尔·维林加"]
    assert history == original


@pytest.mark.parametrize("same_scene", [True, False])
def test_legacy_missing_radio_event_requires_stable_scene_and_confirmed_person(street, same_scene):
    cp = {"scenario": "s1", "people": [{"name": "比尔·维林加", "place": "room_hall", "detail": ""}]}
    history = [{"role": "assistant", "dialogue_state": dict(cp, people=[]), "content": BEACH,
                "graph_progress": kp_agency.progress_key(street.narrative) if same_scene else "obsolete"},
               {"role": "assistant", "dialogue_state": cp, "content": "比尔·维林加点头。"}]
    d = Dialogue(street, 1, history)
    assert bool(kp.inquiry_guard("跟警察说我说过", street, 1, d)) is not same_scene


@pytest.mark.parametrize("text", ["问警察在哪里", "询问警察局在哪里", "通过对讲机跟警察说", "回忆比尔警官说的话"])
def test_indirect_and_remote_are_not_face_to_face(street, text):
    d = Dialogue(street, 1, [])
    d.observe("", BEACH)
    assert not kp.inquiry_guard(text, street, 1, d)
    assert d.selected is None
