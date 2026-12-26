"""Private human-keeper data. Call under room_lock, after verifying the live seat."""
from datetime import datetime
from uuid import uuid4

from flask import session

from trpg_server import room_kp
from trpg_server.agents import scene_travel
from trpg_server.agents.room_state import mutate_room_state
from trpg_server.agents.tools import private_intel
from trpg_server.room_access import find_active_member


class Refusal(ValueError):
    def __init__(self, message, status=400, code="invalid_action"):
        super().__init__(message)
        self.status = status
        self.code = code


def text(value, limit=2000):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
        raise Refusal(f"请填写 1 到 {limit} 字")
    return value.strip()


def now():
    return datetime.now().isoformat(timespec="seconds")


def author(info):
    member = find_active_member(info, session["user_id"])
    return dict(id=uuid4().hex, author_id=str(member["user_id"]),
                author_name=member.get("nickname") or member.get("username") or "KP", created_at=now())


def announce(info):
    room_kp.emit(info, "keeper_changed", [m["user_id"] for m in room_kp.active_kp_members(info)])


def require_ai(info, uid):
    """Validate the live seat for both halves of a long-running keeper request."""
    if not room_kp.is_human_kp_mode(info) or not room_kp.is_room_kp(info, uid):
        raise Refusal("当前不是在席 KP", 403, "not_keeper")
    if info.get("archived"):
        raise Refusal("房间已归档，守密人手册只读", 409, "room_archived")
    if not room_kp.ai_available(info):
        raise Refusal("本房间已关闭 AI", 409, "ai_disabled")


def version(info):
    seats = tuple((str(m["user_id"]), m["kp_seat"], m.get("kp_since"))
                  for m in room_kp.active_kp_members(info))
    return private_intel.branch(info), info.get("kp_revision"), seats


def world(directory, info, state, runtime=None):
    """Read the same scene for a keeper request or a background job without a Flask session."""
    from trpg_server.agents.context import AgentRequestContext
    from trpg_server.agents.narrative.runtime import NarrativeRuntime, NarrativeRuntimeError
    from trpg_server.agents.narrative.state_store import narrative_from_room_state
    from trpg_server.room_ops.storage import _get_scenarios_dir
    from trpg_server.scenario_store import load_scenario_by_id

    if runtime is None and info.get("scenario_id"):
        try:
            runtime = NarrativeRuntime.load(AgentRequestContext(
                room_id=str(info["id"]), room_dir=directory, scenarios_dir=_get_scenarios_dir()))
        except NarrativeRuntimeError:
            pass  # Legacy scenario without a narrative graph.
    story = runtime.narrative if runtime else narrative_from_room_state(state)
    location = story.get("location") or state.get("active_scene_id")
    node = runtime.node(location) if runtime and location else None
    scene = node.to_dict() if node else {}
    if not scene and info.get("scenario_id"):
        _, scenario = load_scenario_by_id(_get_scenarios_dir(), info["scenario_id"], info.get("scenario_version"))
        scenario = scenario or {}
        scenes = scenario.get("scenes") or scenario.get("modules") or []
        scene = next((row for row in scenes if isinstance(row, dict) and location
                      and str(row.get("scene_id") or row.get("id")) == str(location)), {})
    return runtime, story, location, scene


def update(directory, mutate):
    def edit(state):
        mutate(state.setdefault("keeper_extensions", {}))
    mutate_room_state(directory, edit)


def manage_notes(directory, info, data):
    def edit(ext):
        notes = ext.setdefault("notes", [])
        if data["action"] == "note":
            notes.append(dict(**author(info), text=text(data.get("text"))))
            del notes[:-200]
        else:
            note = next((n for n in notes if n["id"] == data.get("id")), None)
            if not note:
                raise Refusal("留言不存在", 404, "note_missing")
            if note["author_id"] != str(session["user_id"]):
                raise Refusal("只能删除自己的留言", 403, "not_author")
            notes.remove(note)
    update(directory, edit)


def eligible_players(info):
    return {uid: member for uid, member in scene_travel.card_members(info).items()
            if not member.get("is_spectator") and
            not any(member.get(key) in ("observer", "spectator") for key in ("room_role", "role"))}


def ensure_whispers(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS kp_whispers(
            id TEXT PRIMARY KEY, room TEXT NOT NULL, epoch TEXT NOT NULL,
            uid TEXT NOT NULL, card TEXT NOT NULL, sender TEXT NOT NULL,
            body TEXT NOT NULL, created TEXT NOT NULL, seen_by_kp INTEGER NOT NULL DEFAULT 0);
        CREATE INDEX IF NOT EXISTS kp_whispers_scope ON kp_whispers(room,epoch,uid,card);
    """)


def whisper_scope(info, uid, card):
    if not info or not room_kp.is_human_kp_mode(info):
        return None
    member = eligible_players(info).get(uid)
    return private_intel.book_scope(member, str(info["id"]), info, card)


def send_whisper(db, info, uid, card, body):
    scope = whisper_scope(info, uid, card)
    if not scope:
        raise Refusal("请使用当前参团调查员递纸条", 403, "not_investigator")
    sender = eligible_players(info)[uid]["character_card"]["name"]
    db.execute("""INSERT INTO kp_whispers(id,uid,room,card,epoch,sender,body,created)
                  VALUES(?,?,?,?,?,?,?,?)""", (uuid4().hex, *scope, sender, text(body), now()))


def sent_whispers(db, info, uid, card):
    scope = whisper_scope(info, uid, card)
    if not scope:
        return []
    return [dict(row) for row in db.execute(
        """SELECT id,body,created,seen_by_kp FROM kp_whispers
           WHERE uid=? AND room=? AND card=? AND epoch=? ORDER BY rowid DESC""", scope)]


def read_whisper(db, info, key):
    params = (str(info["id"]), private_intel.branch(info), text(key, 64))
    row = db.execute("SELECT uid FROM kp_whispers WHERE room=? AND epoch=? AND id=?", params).fetchone()
    if not row:
        raise Refusal("本分支没有这张纸条", 404, "whisper_missing")
    db.execute("UPDATE kp_whispers SET seen_by_kp=1 WHERE room=? AND epoch=? AND id=?", params)
    return [row["uid"]]


def snapshot(directory, info, db, state):
    from trpg_server import keeper_actions, keeper_bookkeeper
    from trpg_server.agents.tools.combat import _combat_summary_state
    ext = state.get("keeper_extensions") or {}
    epoch = private_intel.branch(info)
    people = eligible_players(info)
    letters = []
    for row in db.execute(
            """SELECT id,uid,card,sender,body,created,seen_by_kp FROM kp_whispers
               WHERE room=? AND epoch=? ORDER BY rowid DESC""", (str(info["id"]), epoch)):
        letter = dict(row)
        member = people.get(row["uid"])
        letter["can_reply"] = bool(member and private_intel.book_scope(
            member, str(info["id"]), info, str(member["character_card"].get("id") or ""))[2] == row["card"])
        letters.append(letter)
    combat = state.get("combat") or {}
    summary = _combat_summary_state(combat) if combat.get("active") else None
    if summary:
        current = combat["combatants"].get(summary["current"]) or {}
        summary.update(id=combat.get("id"), npc_turn=not current.get("is_player"),
                       weapons=current.get("weapons") or [], log=(combat.get("log") or [])[-5:])
    return dict(notes=ext.get("notes", []), whispers=letters,
                bookkeeper_mode=keeper_bookkeeper.mode(info),
                suggestions=ext.get("suggestions", []) if ext.get("suggestions_epoch") == epoch else [],
                advisor=ext.get("advisor", []) if ext.get("advisor_epoch") == epoch else [],
                bag_requests=keeper_actions.bag_requests(directory, info, ext),
                combat=summary,
                ai_enabled=room_kp.ai_available(info), archived=bool(info.get("archived")))
