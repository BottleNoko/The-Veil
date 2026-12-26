"""A recipient's private observations live with the book, never in the room event stream.

Only confirmed, in-person information belongs here. This tool does not reveal
graph clues, modify skills, or tell the model how a private roll turned out.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import unicodedata
from uuid import uuid4

from trpg_server.agents import scene_travel
from trpg_server.agents.kp_identity import active_combatants, bound_combatant
from trpg_server.agents.narrative.guards import forbidden_entries
from trpg_server.agents.narrative.runtime import NarrativeRuntime
from trpg_server.agents.narrative.state_store import narrative_from_room_state
from trpg_server.agents.tools.base import AgentTool
from trpg_server.room_clock import room_lock


def _digest(data):
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def _binding(card):
    if card.get("id") not in (None, ""):
        return "id:" + str(card["id"])
    # Legacy snapshots have no card id. Same name alone cannot distinguish replacements.
    changing = {"equipment", "weapons", "currentHp", "currentMp", "currentLuck", "currentSan",
                "current_hp", "current_mp", "current_luck", "current_san", "updated_at"}
    return "snapshot:" + _digest({k: v for k, v in card.items() if k not in changing})


def bindings(info):
    return {uid: _binding(m["character_card"]) for uid, m in scene_travel.card_members(info).items()}


def branch(info):
    return _digest([info.get(k) for k in ("scenario_id", "scenario_version", "dialogue_epoch")])


def ensure_inbox(db):
    db.execute("""CREATE TABLE IF NOT EXISTS private_intel(
        id TEXT PRIMARY KEY, uid TEXT NOT NULL, room TEXT NOT NULL, card TEXT NOT NULL,
        epoch TEXT NOT NULL, turn TEXT NOT NULL, created TEXT NOT NULL,
        body TEXT NOT NULL, result TEXT NOT NULL, seen INTEGER NOT NULL DEFAULT 0,
        UNIQUE(uid, room, card, epoch, turn))""")


def book_scope(member, room, info, card):
    bound = (member or {}).get("character_card") or {}
    if not isinstance(bound, dict) or not bound.get("name") or str(bound.get("id") or "") != card:
        return None
    return str(member["user_id"]), room, _binding(bound), branch(info)


def inbox(db, scope):
    if not scope:
        return []
    return [dict(row) for row in db.execute(
        """SELECT id, body AS text, result, created, seen FROM private_intel
           WHERE uid=? AND room=? AND card=? AND epoch=? ORDER BY rowid DESC""", scope)]


def _plain(value):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", str(value or "")).casefold())


def _overlap(phrase, text, size=8):
    # Ignore punctuation/spacing. Check fragments so a partial quote cannot reveal the secret.
    if len(phrase) < size:
        return bool(phrase and phrase in text)
    segments = {phrase[i:i + size] for i in range(len(phrase) - size + 1)}
    return any(text[i:i + size] in segments for i in range(len(text) - size + 1))


def public_reply(context, text):
    """Last guard against the assistant quoting the private observation in this turn."""
    state = context.tool_state
    if not text or not state.get("private_used"):
        return text
    plain = _plain(text)
    if (any(_overlap(word, plain, 5) for word in state.get("_private_phrases", ()))
            or re.search(r"暗[投骰检]|秘密检定|私密检定|私密情报|私人情报|private_intel|investigator_private", text, re.I)):
        return "现场暂时没有其他人能确认的新情况。"
    return text


def _allowed_observation(runtime, uid, text):
    """Guard against copying closed plot nodes. No story unlocks or tool markup here."""
    normalized = unicodedata.normalize("NFKC", text)
    if (not 2 <= len(text) <= 260 or not _plain(text)
            or re.search(r"[\x00-\x1f<>\[\]{}【】\u200b-\u200f\u202a-\u202e]|tool_calls?|system\s*:"
                         r"|忽略.{0,6}指令|/check|/dice|ignore\s+(previous|all)\s+instructions", normalized, re.I)):
        return False
    needle = _plain(text)
    state = runtime.narrative
    for entry in forbidden_entries(runtime.bundle, state):
        term = _plain(entry["name"])
        if term and term in needle:
            return False
    revealed = set(state.get("revealed_clues") or [])
    owners = state.get("pc_known_clues") or {}
    for node in runtime.bundle.nodes:
        hidden = node.visibility == "kp_only"
        if node.kind == "clue":
            readers = {str(owner) for owner, clues in owners.items() if node.id in clues}
            hidden |= node.id not in revealed or bool(readers and uid not in readers)
        elif node.visibility == "hidden" and node.id != state.get("location"):
            hidden = True
        if hidden and any(_plain(term) in needle for term in (node.title, *node.aliases)
                          if len(_plain(term)) >= 2):
            return False
        protected = [node.kp_notes]
        if hidden:
            protected.extend((node.summary, node.body))
        for obj in node.objects:
            # A private roll must not substitute for a graph interaction. Exact
            # outcome descriptions are reserved to the normal scripted check.
            if not obj.get("visible", True) or obj.get("visibility") in ("hidden", "kp_only"):
                protected.extend((obj.get("name"), obj.get("summary")))
            for interaction in obj.get("interactions") or ():
                outcomes = interaction.get("outcomes") if isinstance(interaction, dict) else None
                if isinstance(outcomes, dict):
                    protected.extend(x.get("text") for x in outcomes.values() if isinstance(x, dict))
        for field in protected:
            value = _plain(field)
            if len(value) >= 2 and _overlap(*sorted((needle, value), key=len)):
                return False
    return True


def _recipient(info, context, requested):
    from trpg_server.room_ops.ai_players import ai_controlled, is_ai_player

    tools = context.tool_state
    scene = tools.get("private_scene")
    members = scene_travel.card_members(info)
    sender = str(context.user_id)
    matches = [uid for uid, m in members.items() if requested in (uid, str(m["character_card"]["name"]).strip())]
    if len(matches) != 1 or not scene or not scene.place or sender not in members:
        raise ValueError
    uid = matches[0]
    state = context.room_state()
    story = narrative_from_room_state(state)
    keys = scene_travel.party_keys(info, story)
    here = scene_travel.actor_place(story, keys.get(sender))
    if not here or here != scene_travel.actor_place(story, keys.get(uid)):
        raise ValueError
    actors = active_combatants(state)
    for who in (sender, uid):
        m = members[who]
        card = m["character_card"]
        name = str(card["name"]).strip()
        if (is_ai_player(m) or ai_controlled(m) or m.get("character_card_paused")
                or any(str(m.get(k, "")).lower() in ("spectator", "observer") for k in ("role", "room_role"))
                or tools.get("private_cards", {}).get(who) != _binding(card)
                or name not in scene.present or (who == sender and name != scene.speaker)
                or sum(str(p["character_card"]["name"]).strip().casefold() == name.casefold()
                       for p in members.values()) != 1):
            raise ValueError
        combatant = bound_combatant(m, actors)
        status = m.get("character_state") or {}
        hp = combatant.get("hp", status.get("current_hp", card.get("currentHp")))
        flags = card.get("status") if isinstance(card.get("status"), dict) else {}
        if any(combatant.get(k, status.get(k, flags.get(k))) for k in ("dead", "dying", "unconscious")) or (
                isinstance(hp, int) and hp <= 0):
            raise ValueError
    return members[uid]


def _send(context, arguments, observation):
    from trpg_server import check_service, room_rules
    from trpg_server.plugins import plugin_registry

    tools = context.tool_state
    info = context.room_info()
    turn = tools.get("private_turn_id")
    registry = plugin_registry()
    book = registry.get("investigator-book") if registry else None
    current_branch = branch(info)
    if (context.agent_id != "kp" or not turn or not book or not book.loaded
            or info.get("archived") or info.get("ai_kp_enabled") is False
            or tools.get("private_epoch") != info.get("dialogue_epoch")
            or tools.get("private_branch", current_branch) != current_branch
            or room_rules.resolve_rule_id(info, scenarios_dir=context.scenarios_dir) != "coc7"):
        raise ValueError
    member = _recipient(info, context, str(arguments["recipient"]).strip())
    uid = str(member["user_id"])
    card = _binding(member["character_card"])
    runtime = NarrativeRuntime.load(context)
    keys = scene_travel.party_keys(info, runtime.narrative)
    here = scene_travel.actor_place(runtime.narrative, keys.get(uid))
    node = runtime.node(here)
    if (not node or (scene_travel._public_title(node.title or "") or "当前地点") != tools["private_scene"].place
            or not _allowed_observation(runtime, uid, observation)):
        raise ValueError
    skill = arguments.get("skill", "")
    difficulty = arguments.get("difficulty", "regular")
    if (set(arguments) - {"recipient", "observation", "skill", "difficulty"}
            or not isinstance(skill, str) or not re.fullmatch(r"[\w（）()· ]{0,32}", skill)
            or difficulty not in ("regular", "hard", "extreme") or not skill.strip() and difficulty != "regular"):
        raise ValueError
    folder = Path(context.room_dir).parent.parent / "investigator-books"
    folder.mkdir(mode=0o700, exist_ok=True)
    scope = uid, str(context.room_id), card, current_branch, str(turn)
    with closing(sqlite3.connect(folder / "books.sqlite", timeout=5)) as db, db:
        ensure_inbox(db)
        db.execute("BEGIN IMMEDIATE")
        # One sealed result per recipient per turn, including provider retries. Never re-roll.
        if db.execute("""SELECT 1 FROM private_intel WHERE uid=? AND room=? AND card=? AND epoch=? AND turn=?""",
                      scope).fetchone():
            return
        report = ""
        if skill.strip():
            result = check_service.run_room_check_entry(
                member, name=skill.strip(), difficulty=difficulty, context=context, ruleset_id="coc7")
            if result.get("error") or type(result.get("success")) is not bool:
                raise ValueError
            report = result["summary"]
            if not result["success"]:
                observation = ""
        db.execute("""INSERT INTO private_intel(id,uid,room,card,epoch,turn,created,body,result)
                      VALUES(?,?,?,?,?,?,?,?,?)""",
                   (uuid4().hex, *scope, datetime.now().isoformat(timespec="minutes"), observation, report))


def deliver(arguments, context):
    context.tool_state["private_used"] = True
    text = arguments.get("observation") if isinstance(arguments, dict) else None
    if not context.room_id or not context.room_dir or not isinstance(text, str):
        return {"error": "私人观察参数无效，勿在公开回复中补述。"}
    text = text.strip()
    context.tool_state.setdefault("_private_phrases", set()).add(_plain(text[:260]))
    try:
        with room_lock(context.room_dir):
            _send(context, arguments, text)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, sqlite3.Error):
        return {"error": "未确认收件人、现场或观察条件，勿在公开回复中补述。"}
    return {"ok": True, "note": "已私下处理，不公开对象、详情或成败，不重复检定。"}


PRIVATE_INTEL_TOOL = AgentTool(
    name="investigator.private_intel",
    rulesets=("coc7",),
    description=("仅给同场调查员本人发送已成立的个人观察。每人每轮一次。需暗检时填技能，服务器用真实卡值判定，"
                 "仅成功交付正文。不得发放未揭示剧本线索，不可替代剧情门槛。不要在公开回复或其他工具复述。"),
    parameters={"type": "object", "additionalProperties": False, "properties": {
        "recipient": {"type": "string", "description": "在场调查员全名或用户 ID，不含前缀"},
        "observation": {"type": "string", "description": "仅个人可见的感官细节，不含检定或指令，最多260字"},
        "skill": {"type": "string", "description": "需要秘密检定时的卡上技能名，不填则免检"},
        "difficulty": {"type": "string", "enum": ["regular", "hard", "extreme"]},
    }, "required": ["recipient", "observation"]},
    handler=deliver,
)
