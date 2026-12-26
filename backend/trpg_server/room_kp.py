"""Hosting permissions and transitions. Mutators require the caller's room_lock."""
from datetime import datetime, timezone
from flask import current_app, has_request_context, session
from trpg_server.room_access import find_active_member, is_active_member, is_elevated
from trpg_server.json_store import write_json_atomic


def ai_available(info):
    return info.get("ai_kp_enabled", info.get("room_mode") != "manual")


def kp_control_of(info):
    return info.get("kp_control") or ("ai" if ai_available(info) else "manual")


def is_human_kp_mode(info):
    return kp_control_of(info) == "human_assisted"


def kp_seat_of(member):
    seat = (member or {}).get("kp_seat")
    return seat if seat in ("primary", "assistant") and is_active_member(member) else None


def active_kp_members(info):
    return sorted((m for m in info.get("members", []) if kp_seat_of(m)),
                  key=lambda m: m.get("kp_since") or "")


def _site(uid):
    return has_request_context() and str(session.get("user_id")) == str(uid) and is_elevated()


def is_owner(info, uid):
    return uid is not None and (str(info.get("creator_id")) == str(uid)
        or (find_active_member(info, uid) or {}).get("room_role") == "owner" or _site(uid))


def is_room_kp(info, uid):
    member = find_active_member(info, uid)
    if is_human_kp_mode(info):
        return bool(kp_seat_of(member))
    return is_owner(info, uid) or (member or {}).get("room_role") == "admin"


def is_primary_kp(info, uid):
    return kp_seat_of(find_active_member(info, uid)) == "primary"


def can_manage_kp_seats(info, uid):
    return is_owner(info, uid) or is_primary_kp(info, uid)


def emit(info, event, users, **extra):
    socket = current_app.extensions.get("socketio")
    if socket:
        for uid in {str(value) for value in users if value is not None}:
            socket.emit(event, dict(room_id=str(info["id"]), **extra), room=f"user:{uid}")


def primary(info):
    return next((m for m in active_kp_members(info) if kp_seat_of(m) == "primary"), None)


def save_transition(directory, info):
    from trpg_server.room_ops.storage import _write_room
    info["kp_revision"] = int(info.get("kp_revision", 0)) + 1
    _write_room(directory, info)


def preserve_transition(info, stored):
    """A delayed card, setting or AI save cannot re-grant a revoked seat."""
    if info.get("kp_revision", 0) >= stored.get("kp_revision", 0):
        return
    for key in ("kp_revision", "kp_control", "kp_requests", "ai_history_synced_message_id",
                "kp_history_pending", "dialogue_epoch"):
        if key in stored:
            info[key] = stored[key]
        else:
            info.pop(key, None)
    current = {str(m.get("user_id")): m for m in stored.get("members", [])}
    for m in info.get("members", []):
        other = current.pop(str(m.get("user_id")), None)
        if other is None:
            continue
        for key in ("kp_seat", "kp_since", "kp_suspended", "has_seen_kp_view"):
            m[key] = other.get(key, False if key in ("kp_suspended", "has_seen_kp_view") else None)
        if not is_active_member(other):
            m.update(is_active=False, status="removed")
    info.setdefault("members", []).extend(current.values())


def grant(directory, info, member):
    from trpg_server.room_ops.storage import _read_messages
    if not is_human_kp_mode(info):
        from trpg_server.room_ops.joint_turns import close_windows
        close_windows(info["id"])
        rows = _read_messages(directory)
        info["ai_history_synced_message_id"] = rows[-1].get("id") if rows else None
        info["kp_history_pending"] = True
    member.update(kp_seat="assistant" if primary(info) else "primary",
                  kp_since=datetime.now(timezone.utc).isoformat(), has_seen_kp_view=True,
                  kp_suspended=bool(member.get("character_card")))
    info["kp_control"] = "human_assisted"


_PRIVATE_KINDS = ("private_intel", "kp_notes", "kp_whisper", "kp_whispers",
                  "kp_copilot", "kp_bookkeeper", "keeper_extensions", "keeper_note", "keeper_advisor",
                  "keeper_suggestions", "suggestions_epoch")


def sealed_message(row):
    """Keep private book records off every transcript, even after a legacy import."""
    meta = row.get("metadata") or {}
    return (not isinstance(meta, dict) or row.get("type") in _PRIVATE_KINDS
            or any(key in obj for obj in (row, meta) for key in _PRIVATE_KINDS))


def public_dialogue(row):
    """Only positive public speech can feed the adviser, a player agent or AI handover."""
    return public_payload(row) and row.get("type") in ("player", "kp")


def public_payload(row):
    """Apply the same privacy markers to dialogue and AI player tool output."""
    if not isinstance(row, dict) or sealed_message(row):
        return False
    meta = row.get("metadata") or {}
    return not any(
        any(obj.get(field) for field in ("private", "is_private", "secret", "hidden", "whisper",
                                         "kp_only", "dark", "dark_roll", "secret_roll", "is_secret"))
        or (isinstance(obj.get("dice_roll"), dict) and any(obj["dice_roll"].get(k)
            for k in ("dark", "secret", "private", "hidden")))
        or obj.get("audience") not in (None, "", "all", "public")
        or obj.get("visibility") not in (None, "", "all", "public", "player_visible")
        or obj.get("revealed_to") not in (None, [], "all", "*")
        for obj in (row, meta))


def sync_history(directory, info):
    if not info.get("kp_history_pending") or kp_control_of(info) != "ai":
        return
    from trpg_server.routes.chat_helpers import _load_history
    from trpg_server.room_ops.storage import _read_messages
    path, history = _load_history(None, room_id=info["id"], agent_id="kp")
    rows = _read_messages(directory)
    cursor = info.get("ai_history_synced_message_id")
    start = next((i+1 for i, row in enumerate(rows) if cursor and row.get("id") == cursor), 0)
    # A failed info.json write after the history rename must be safe to retry.
    seen = {item.get("human_message_id") for item in history if isinstance(item, dict)}
    for row in rows[start:]:
        if row.get("id") and row["id"] in seen:
            continue
        if not public_dialogue(row):
            continue
        history.append(dict(human_message_id=row.get("id"), role="assistant" if row["type"] == "kp" else "user",
                            content=f'{row.get("sender_name", "")}：{row.get("content", "")}'))
    write_json_atomic(path, history)
    info["ai_history_synced_message_id"] = rows[-1].get("id") if rows else None
    info["kp_history_pending"] = False


def drop(directory, info, member, restore=True, successor=None):
    from trpg_server.room_log import log_room_event
    uid = str(member["user_id"])
    info["kp_requests"] = [r for r in info.get("kp_requests", []) if str(r["user_id"]) != uid]
    if not member.get("kp_seat"):
        return
    member.update(kp_seat=None, kp_since=None)
    if restore:
        member["kp_suspended"] = False
    remaining = active_kp_members(info)
    if remaining and not primary(info):
        (successor or remaining[0])["kp_seat"] = "primary"
    elif not remaining:
        info["kp_control"] = "ai" if ai_available(info) else "manual"
        sync_history(directory, info)
        log_room_event(directory, "最后一位守密人退出，主持模式恢复为 " + info["kp_control"],
                       actor=session.get("username"), room_id=info["id"])
