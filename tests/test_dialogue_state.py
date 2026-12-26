"""Check the small KP-side conversation checkpoint without contacting a model."""
import json

import pytest

from test_narrative_tools import _context
from test_scene_presence import bundle
from trpg_server.agents import kp_agency, kp_continuity as kp
from trpg_server.agents.kp_dialogue import Dialogue
from trpg_server.agents.narrative.model import NarrativeNode
from trpg_server.agents.narrative.runtime import NarrativeRuntime
from trpg_server.agents.narrative.store import save_bundle
from trpg_server.routes.chat_helpers import _compact_history_with_ai


@pytest.fixture
def street(tmp_path):
    ctx = _context(tmp_path)
    graph = bundle()
    graph.nodes.append(NarrativeNode(id="paisley", kind="npc", title="佩斯利·刘易斯", aliases=["佩斯利"],
                                     visibility="hidden", parent="room_hall"))
    graph.nodes.append(NarrativeNode(id="private", kind="npc", title="隐名人", visibility="kp_only"))
    save_bundle(ctx.scenarios_dir / "s1", graph)
    runtime = NarrativeRuntime.load(ctx)
    runtime.narrative["npc_state"] = {"paisley": {"visible": True, "location": "room_cellar"}}
    runtime.room_info["members"] = [{"user_id": 1, "username": "player", "character_card": {"name": "福摩斯"}}]
    return runtime


def pair(runtime, line):
    return [{"role": "user", "speaker": {"user_id": 1}, "content": "我站定。"},
            {"role": "assistant", "content": line, "graph_progress": kp_agency.progress_key(runtime.narrative)}]


def test_upgrade_unchanged_history_preserves_short_names_and_graph_permissions(street):
    history = pair(street, "佩斯利没有立刻接话，先把目光从马丁的笔记本上挪开。她抬起头。")
    history += pair(street, "马丁把本子从腋下抽出来，翻到前面几页。‘今天上午？’他看向你。")
    for target, expected in [("她", "佩斯利"), ("女人", "佩斯利"), ("他", "马丁"), ("马丁", "马丁"),
                             ("佩斯利", "佩斯利"), ("佩斯利·刘易斯", "佩斯利")]:
        dialogue = Dialogue(street, 1, history)
        assert not kp.inquiry_guard(f"低声跟{target}说，你好。", street, 1, dialogue)
        assert dialogue.selected["name"] == expected
        assert kp.npc_presence(street, street.bundle.node("paisley"), "room_hall") != "present"
    assert street.narrative["npc_state"] == {"paisley": {"visible": True, "location": "room_cellar"}}


@pytest.mark.parametrize("change", ["different_player", "moved", "compact", "missing_progress", "rewind"])
def test_legacy_fallback_requires_location_and_source(street, change):
    history = pair(street, "马丁把笔记本拿了出来。")
    if change == "different_player":
        history[0]["speaker"]["user_id"] = 2
    if change == "moved":
        street.narrative["location"] = "room_cellar"
    if change == "compact":
        history[1]["compact"] = True
    if change == "missing_progress":
        history[1].pop("graph_progress")
    if change == "rewind":
        street.room_info["dialogue_epoch"] = "after"
    assert not Dialogue(street, 1, history).people


@pytest.mark.parametrize("restriction", [{"status": "离场"}, {"visible": False}, {"alive": False}, {"status": "失踪"}])
def test_never_override_explicit_absence(street, restriction):
    street.narrative["npc_state"]["paisley"].update(restriction)
    dialogue = Dialogue(street, 1, [])
    dialogue.observe("", "佩斯利看向你。")
    assert kp.inquiry_guard("我对佩斯利说，稍等。", street, 1, dialogue)
    assert dialogue.selected is None


def test_no_players_or_private_characters(street):
    street.narrative["npc_state"]["private"] = {"visible": True}
    dialogue = Dialogue(street, 1, [])
    dialogue.observe("", "福摩斯看向你。隐名人抬手。马丁的笔记本还留在桌上。")
    assert not dialogue.people


def test_compaction_keeps_evidence_out_of_model_and_does_not_parse_summary(street):
    dialogue = Dialogue(street, 1, [])
    dialogue.observe("", "【NPC：马丁】请继续。")
    history = pair(street, "请继续。")
    history[1]["dialogue_state"] = dialogue.checkpoint()

    def summarize(payload):
        assert "dialogue_state" not in json.dumps(payload)
        return {"choices": [{"message": {"content": "托马斯站在门口。"}}]}

    summary = _compact_history_with_ai(summarize, "mock", history)
    restored = Dialogue(street, 1, summary)
    assert not kp.inquiry_guard("向马丁打听老张", street, 1, restored)
    assert restored.selected["name"] == "马丁"
    assert [p["name"] for p in restored.people] == ["马丁"]
    _, issues = kp.review("老张回答道：谁找我？", "向马丁打听老张", [], street.bundle, street.narrative,
                          "standard", runtime=street, user_id=1, dialogue=restored)
    assert "npc_conflict" in issues


def test_tagged_report_is_not_a_stage_direction(street):
    dialogue = Dialogue(street, 1, [])
    dialogue.observe("", "【NPC：店员】我见过他。马丁把纸条递给我。然后他走了。【旁白】佩斯利抬起头。")
    assert [p["name"] for p in dialogue.people] == ["店员", "佩斯利"]
    assert kp.inquiry_guard("对马丁说，你好。", street, 1, dialogue)


def test_remote_name_cannot_be_introduced_in_answer_to_indirect_inquiry(street):
    dialogue = Dialogue(street, 1, [])
    _, issues = kp.review("老张抬头看向你，低声说：“是我。”", "向店员打听老张", [], street.bundle,
                          street.narrative, "standard", runtime=street, user_id=1, dialogue=dialogue)
    assert "npc_conflict" in issues


def test_recover_only_at_the_confirmed_players_location_in_a_split(street):
    street.narrative.update(party_split=True, party_locations={"1": "room_hall", "2": "room_cellar"})
    history = pair(street, "马丁把本子拿了出来。")
    dialogue = Dialogue(street, 1, history)
    assert not kp.inquiry_guard("对马丁说，等一下。", street, 1, dialogue)
    assert dialogue.selected["name"] == "马丁"
    assert not Dialogue(street, 2, history).people
