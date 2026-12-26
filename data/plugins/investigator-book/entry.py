"""Personal books live outside room exports. Only confirmed clue snapshots are public to members."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from flask import after_this_request, current_app, Blueprint, abort, jsonify, request, session
from trpg_server import keeper_extensions as ext, room_clock, room_kp
from trpg_server.responses import error_response
from trpg_server.room_ops.storage import _read_room
from trpg_server.room_access import rooms_dir, find_room, find_active_member
from trpg_server.agents.tools import private_intel

bp = Blueprint("investigator_book", __name__, url_prefix="/api/plugins/investigator-book")


def database():
    folder = Path(rooms_dir()).parent / "investigator-books"
    folder.mkdir(mode=0o700, exist_ok=True)
    db = sqlite3.connect(folder / "books.sqlite", timeout=5)
    db.row_factory = sqlite3.Row
    db.executescript("""
    CREATE TABLE IF NOT EXISTS books(
      uid TEXT, room TEXT, card TEXT, title TEXT, rev INTEGER, body TEXT,
      PRIMARY KEY(uid,room,card));
    CREATE TABLE IF NOT EXISTS shares(
      id INTEGER PRIMARY KEY AUTOINCREMENT, room TEXT, uid TEXT, card TEXT,
      clue TEXT, author TEXT, body TEXT, UNIQUE(room,uid,card,clue));
    CREATE INDEX IF NOT EXISTS byroom ON shares(room);
    """)
    private_intel.ensure_inbox(db)
    ext.ensure_whispers(db)
    return db


def identify():
    if not session.get("user_id"):
        abort(401)
    # Detect changed sessions in other tabs before reading or uploading cached data.
    if request.headers.get("X-Book-User") != str(session["user_id"]):
        abort(403)


def private(response):
    response.headers["Cache-Control"] = "private, no-store"
    return response


def valid(record, draft=False):
    if not isinstance(record, dict) or not isinstance(record.get("text"), str):
        return False
    allowed = {"id","text","time","ref","source","status","pin"}
    if not draft and not record.get("id"):
        return False
    return all(k in allowed and (isinstance(v, bool) if k == "pin" else
               isinstance(v, str) and len(v) <= (100000 if k == "text" else 512))
               for k, v in record.items())


def encode(doc):
    if not isinstance(doc, dict) or set(doc) != {"notes","clues","drafts"}:
        abort(400)
    for kind in ("notes","clues"):
        rows = doc[kind]
        if not isinstance(rows, list) or not all(valid(r) for r in rows):
            abort(400)
        if len({r["id"] for r in rows}) != len(rows):
            abort(400)
    if not isinstance(doc["drafts"], dict) or not all(
        k in ("notes","clues") and valid(v, True) for k,v in doc["drafts"].items()
    ):
        abort(400)
    return json.dumps(doc, ensure_ascii=False)


def handouts(directory, info, uid):
    """The handbook always uses the recipient view, including for room owners."""
    from trpg_server.props import policy, props_enabled, props_settings, registry, store
    if not directory or not store.props_root(directory).is_dir() or not props_enabled(props_settings(current_app.config.get("CONFIG_DIR")), info.get("house_rules")):
        return []
    result = []
    for entry in store.list_index(directory):
        if not policy.can_view(entry, uid, is_kp=False):
            continue
        pid = entry.get("id")
        if not store.is_valid_prop_id(pid):
            continue
        view = policy.visible_spec(store.read_prop(directory, pid), uid, is_kp=False)
        if view is None:
            continue
        fields = view.get("fields") or {}
        try:
            keys = [f["key"] for f in registry.get_template(view["template_id"])["fields"]]
        except (registry.UnknownTemplate, KeyError):
            keys = list(fields)
        text = "\n".join(str(fields[k]).strip() for k in keys if str(fields.get(k) or "").strip())
        result.append(dict(id="paper-kp-"+pid, ref=view.get("title") or "未命名资料",
                           text=text, delivery="全房间" if policy.visibility_mode(view)=="revealed" else "指定收件人"))
    return result


def discovered(directory, info, member, card):
    """Live read-only clues. Never copy plot entries into personal notes or the shared board."""
    from trpg_server.agents.narrative.state_store import load_narrative_state
    from trpg_server.agents.narrative.store import load_bundle, NarrativeStoreError
    from trpg_server.agents.narrative.visibility import assert_no_kp_only
    from trpg_server.scenario_store import load_scenario_by_id

    scenarios = current_app.config.get("SCENARIOS_DIR")
    character = member.get("character_card") or {}
    if not scenarios or not info.get("scenario_id") or not card or str(character.get("id")) != card:
        return []
    state = load_narrative_state(directory)
    ids = state.get("revealed_clues") or []
    objects = state.get("keeper_objects", {})
    if not ids and not objects:
        return []
    try:
        descriptor, _ = load_scenario_by_id(Path(scenarios), info["scenario_id"], info.get("scenario_version"))
        bundle = load_bundle(descriptor.parent) if descriptor else None
    except (OSError, ValueError, NarrativeStoreError):
        return []
    if not bundle:
        return []
    owners = {}
    for who, clues in (state.get("pc_known_clues") or {}).items():
        for cid in clues:
            owners.setdefault(cid, set()).add(str(who))
    # Match a player id exactly. Old saves may use a card id/name. Fail closed on collisions.
    identities = {}
    for actor in info.get("members", []):
        bound = actor.get("character_card") or {}
        for key in (actor.get("user_id"), bound.get("id"), bound.get("name")):
            if key:
                identities.setdefault(str(key), set()).add(str(actor.get("user_id")))
    mine = {key for key, users in identities.items() if users == {str(member["user_id"])}}
    result = []
    for scene in bundle.nodes:
        for obj in scene.objects:
            key = f'{scene.id}/{obj.get("id")}'
            if key not in objects or obj.get("visibility") == "kp_only":
                continue
            audience = objects[key]
            if audience and str(member["user_id"]) not in audience:
                continue
            title, text = obj.get("name") or "场景物件", obj.get("summary") or ""
            if not assert_no_kp_only(title + " " + text, bundle):
                result.append(dict(id="paper-object-" + key, ref=title, text=text,
                                   delivery="指定调查员" if audience else "全房间"))
    for cid in dict.fromkeys(ids):
        if cid in owners and not owners[cid].intersection(mine):
            continue
        node = bundle.node(cid)
        if not node or node.kind != "clue" or node.visibility == "kp_only":
            continue
        title = node.title or "已发现线索"
        summary = node.summary or ""
        if assert_no_kp_only(title + " " + summary, bundle):
            continue
        result.append(dict(id="paper-scene-"+cid, ref=title, text=summary,
                           delivery="指定调查员" if cid in owners else "全房间"))
    return result


@bp.get("/history")
def history():
    identify()
    with closing(database()) as db:
        return private(jsonify([dict(r) for r in db.execute(
            "SELECT room,card,title FROM books WHERE uid=? ORDER BY rowid DESC",
            (str(session["user_id"]),))]))


def personal_status(directory, room, member, card):
    """Only the active caller's bound card. Never reveal pending poison or KP notes."""
    from trpg_server.agents.room_state import load_room_state
    from trpg_server.agents.kp_identity import TurnIdentity, active_combatants, bound_combatant
    from trpg_server.routes.chat_helpers import _load_history
    from trpg_server.routes.characters import _load_room_member_card

    character = (member or {}).get("character_card") or {}
    if not card or str(character.get("id") or "") != card:
        return None
    uid = str(member["user_id"])
    state = member.get("character_state") or {}
    keys = ("current_hp", "max_hp", "current_san", "max_san", "current_mp", "max_mp",
            "current_luck", "armor", "major_wound", "dying", "dead", "unconscious",
            "temporary_insanity", "indefinite_insanity", "permanent_insanity", "poisoned")
    visible = {k: state[k] for k in keys if k in state}
    room_state = load_room_state(directory)
    actor = bound_combatant(member, active_combatants(room_state))
    for key in ("poisoned", "major_wound", "dying", "dead", "unconscious"):
        if isinstance(actor.get(key), bool):
            visible[key] = actor[key]
    if isinstance(actor.get("hp"), int):
        visible["current_hp"] = actor["hp"]
    # This is a projection of existing play, not a second editable character sheet.
    _, history = _load_history(uid, room)
    identity = TurnIdentity({"members": [member]}, {"user_id": uid}, "", history, room_state=room_state)
    stored = _load_room_member_card(member, character) or {}
    fields = ("occupationName", "age", "gender", "era", "residence", "birthplace", "assets",
              "relationships", "experiencedScenarios", "creditRating", "background")
    profile = {k: stored[k] for k in fields if k in stored} if str(stored.get("id")) == card else {}
    injuries = [{k: row[k] for k in ("value", "reason", "hp_before", "hp_after") if k in row}
                for row in (state.get("injury_records") or [])[:5] if isinstance(row, dict)]
    return dict(state=visible, profile=profile, injuries=injuries, worn=list(identity.worn.get(uid, {})),
                carried=list(identity.carried.get(uid, {})))


@bp.route("/book/<room>", methods=["GET","POST"])
def book(room):
    after_this_request(private)
    identify()
    uid = str(session["user_id"])
    card = request.args.get("card","")
    if len(room)>128 or len(card)>256:
        abort(400)
    scope = (uid,room,card)
    directory, info = find_room(room)
    post = request.method == "POST"
    if post and (not request.is_json or (request.content_length or 0)>3000000):
        abort(413)
    payload = request.get_json() if post else {}
    if not isinstance(payload, dict):
        abort(400)
    # Deliberately outside personal note revision handling. Acquire the room lock
    # before opening a SQLite transaction, in the same order as the keeper view.
    if payload.get("op") == "send-kp-note":
        if not directory:
            abort(403)
        with room_clock.room_lock(directory):
            info = _read_room(directory)
            if not ext.whisper_scope(info, uid, card):
                abort(403)
            if info.get("archived"):
                return error_response("房间已归档，无法递纸条", 409, "room_archived")
            try:
                with closing(database()) as db, db:
                    ext.send_whisper(db, info, uid, card, payload.get("body"))
            except ext.Refusal as exc:
                return error_response(str(exc), exc.status, exc.code)
            ext.announce(info)
            return jsonify(ok=True)
    # Resolve all GET scopes from one locked snapshot before opening books.sqlite.
    if not post and directory:
        with room_clock.room_lock(directory):
            info = _read_room(directory)
    member = find_active_member(info, uid)
    inbox_scope = private_intel.book_scope(member, room, info, card)
    branch_prefix = "intel:" + private_intel.branch(info or {}) + ":"
    with closing(database()) as db, db:
        if post:
            db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT rev,body FROM books WHERE uid=? AND room=? AND card=?",scope).fetchone()
        if not member and not row:
            abort(403)
        rev = row["rev"] if row else 0
        doc = json.loads(row["body"]) if row else {"notes":[],"clues":[],"drafts":{}}
        if post:
            op = payload.get("op")
            if op != "read-intel" and payload.get("rev") != rev:
                return jsonify(stale=True),409
            if op == "save":
                doc = payload.get("doc")
                body = encode(doc)
                rev += 1
                character = (member or {}).get("character_card") or {}
                title = (info or {}).get("name") or room
                title += " · " + (character.get("name") if card and str(character.get("id"))==card else card or "未绑定角色")
                db.execute("""INSERT INTO books VALUES(?,?,?,?,?,?)
                  ON CONFLICT(uid,room,card) DO UPDATE SET rev=excluded.rev,body=excluded.body""",
                  (*scope,title,rev,body))
            elif not member:
                abort(403)
            elif op in ("read-intel", "share-intel"):
                if not inbox_scope or not isinstance(payload.get("id"), str):
                    abort(403)
                item = db.execute(
                    "SELECT id,body FROM private_intel WHERE uid=? AND room=? AND card=? AND epoch=? AND id=?",
                    (*inbox_scope, payload["id"])).fetchone()
                if not item:
                    abort(404)
                db.execute("UPDATE private_intel SET seen=1 WHERE id=?", (item["id"],))
                if op == "read-intel":
                    return private(jsonify(seen=True))
                # Only the exact confirmed observation may be copied. A roll and its
                # outcome stay sealed even after the owner elects to share the clue.
                if not item["body"] or item["body"] != payload.get("text"):
                    abort(409)
                author = member.get("nickname") or member.get("username") or "调查员"
                db.execute("""INSERT OR IGNORE INTO shares(room,uid,card,clue,author,body)
                              VALUES(?,?,?,?,?,?)""",
                           (room, uid, card, branch_prefix + item["id"], author, item["body"]))
            elif op == "share":
                clue = next((x for x in doc["clues"] if x["id"]==payload.get("id")),None)
                if not clue or clue["id"].startswith("intel:") or clue["text"] != payload.get("text"):
                    abort(409)
                author = member.get("nickname") or member.get("username") or "调查员"
                db.execute("""INSERT INTO shares(room,uid,card,clue,author,body) VALUES(?,?,?,?,?,?)
                  ON CONFLICT(room,uid,card,clue) DO UPDATE SET body=excluded.body""",
                  (room,uid,card,clue["id"],author,clue["text"]))
            elif op == "withdraw" and type(payload.get("id")) is int:
                db.execute("DELETE FROM shares WHERE room=? AND uid=? AND id=?",(room,uid,payload["id"]))
            else:
                abort(400)
        shared = []
        if member:
            shared = [dict(r) for r in db.execute(
                """SELECT id,author,body AS text,uid=? AS mine FROM shares WHERE room=?
                   AND (clue NOT LIKE 'intel:%' OR clue LIKE ?) ORDER BY id DESC""",
                (uid, room, branch_prefix + "%"))]
        sealed = private_intel.inbox(db, inbox_scope) if not post else []
        sent = ext.sent_whispers(db, info, uid, card) if not post and directory else []
    result = dict(doc=doc, rev=rev, shared=shared)
    if not post:
        result["whispers"] = sent
        result["private_intel"] = sealed
        result["personal"] = personal_status(directory, room, member, card) if member else None
        result["handouts"] = handouts(directory, info, uid) if member else []
        result["discoveries"] = discovered(directory, info, member, card) if member else []
    return private(jsonify(result))


@bp.route("/keeper/<room>", methods=["GET", "POST"])
def keeper_book(room):
    from trpg_server import keeper, keeper_actions, keeper_ambience, keeper_bookkeeper, keeper_copilot
    from trpg_server import room_rules, room_interlude
    from trpg_server.agents.narrative.runtime import NarrativeRuntimeError
    from trpg_server.room_ops.access import _emit_room_members_changed
    from trpg_server.routes.room_narrative import _open_runtime

    # Plugin route proxy dispatches views without blueprint hooks.
    after_this_request(private)
    identify()
    uid = session["user_id"]
    directory, _ = find_room(room)
    if not directory:
        abort(404)
    data = request.get_json(silent=True) if request.method == "POST" else {}
    action = data.get("action") if isinstance(data, dict) else None
    if action in ("advisor", "analyze_suggestions", *keeper_ambience.ACTIONS):
        try:
            if action in keeper_ambience.ACTIONS:
                return jsonify(ok=True, result=keeper_ambience.execute(directory, data))
            if action == "analyze_suggestions":
                return jsonify(ok=True, **keeper_bookkeeper.analyze(directory, uid))
            keeper_copilot.ask(directory, uid, data)
        except ext.Refusal as exc:
            return error_response(str(exc), exc.status, exc.code)
        except Exception:
            current_app.logger.warning("Keeper service unavailable for room %s", room)
            return error_response("服务暂不可用，请稍后重试", 502, "keeper_service_failed")
        return jsonify(ok=True)
    with room_clock.room_lock(directory):
        info = _read_room(directory)
        if not room_kp.is_human_kp_mode(info) or not room_kp.is_room_kp(info, uid):
            abort(403)
        if request.method == "POST" and info.get("archived"):
            return error_response("房间已归档，守密人手册只读", 409, "room_archived")
        if request.method == "GET":
            runtime = _open_runtime(room)[0] if info.get("scenario_id") else None
            with closing(database()) as db:
                return jsonify(keeper.snapshot(directory, info, runtime, db, personal_status))
        if not isinstance(action, str):
            abort(400)
        if action == "ending" and not room_kp.is_primary_kp(info, uid):
            abort(403)
        recipients, result = [], {}
        try:
            if action in ("apply_suggestions", "dismiss_suggestion"):
                result = keeper_bookkeeper.settle(directory, info, data)
            elif action == "clear_advisor":
                keeper_copilot.clear(directory)
            elif action in ("note", "delete_note"):
                ext.manage_notes(directory, info, data)
            elif action == "read_whisper":
                with closing(database()) as db, db:
                    recipients = ext.read_whisper(db, info, data.get("id"))
            elif action == "request_check":
                result = keeper_actions.request_check(directory, info, data)
            elif action in ("bag_approve", "bag_reject"):
                recipients = keeper_actions.settle_bag(directory, info, data)
            elif action.startswith("combat_"):
                from trpg_server.routes.combat import keeper_action
                keeper_action(directory, info, data)
            else:
                runtime = _open_runtime(room)[0] if info.get("scenario_id") else None
                with closing(database()) as db, db:
                    recipients = keeper.change(directory, info, runtime, db, data)
        except ext.Refusal as exc:
            return error_response(str(exc), exc.status, exc.code)
        except (ValueError, KeyError, TypeError, NarrativeRuntimeError, room_rules.RuleOperationError,
                room_clock.ClockError, room_interlude.InterludeError) as exc:
            return jsonify(error=str(exc)), 400
        ext.announce(info)
        if action in ("ending", "bag_approve"):
            _emit_room_members_changed(room)
        if recipients and action in ("intel", "reveal", "item", "san", "hp", "read_whisper", "bag_approve"):
            room_kp.emit(info, "book_changed", recipients)
        return jsonify(ok=True, **result)
