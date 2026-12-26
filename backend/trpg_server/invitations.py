"""Invite-only mode for the hosted, single-process server."""
import re
import time
from flask import current_app, request, session
from trpg_server.responses import error_response, success_response
from trpg_server.security import get_user_manager
from trpg_server.room_card_occupancy import card_binding_lock

def enabled():
    return current_app.config.get("INVITE_ONLY", False)

def access(user_id=None):
    uid = user_id if user_id is not None else session.get("user_id")
    if not enabled() or not uid:
        return None
    with get_user_manager().db.connect() as db:
        row = db.execute("SELECT access FROM table_access WHERE user_id=?", (uid,)).fetchone()
    return row[0] if row else "PLAYER"

def spectator():
    return session.get("role") == "USER" and access() == "SPECTATOR"

def invitation(days=7, limit=5):
    return dict(expires=int(time.time())+days*86400 if days else 0, limit=limit, used=0)

def valid(info):
    if not info or info.get("archived"):
        return False
    p = info.get("invitation", {})
    return ((not p.get("expires") or time.time() < p["expires"]) and
            (not p.get("limit") or p["used"] < p["limit"]))

def invalid():
    return error_response("邀请已过期、已满或已失效，请向房主索取新链接。", 403, "invite_required")

def consume(info):
    if "invitation" in info:
        info["invitation"]["used"] += 1

def register(manager, username, password, email, ip, data):
    from trpg_server.room_ops.storage import _find_room_by_invite_token
    from trpg_server.room_ops.access import _timestamp, ROOM_ROLE_MEMBER, ROOM_MEMBER_ACTIVE
    from trpg_server.room_rules import save_room_info
    token = session.get("register_invitation")
    if not token or data.get("invite_token", token) != token:
        return invalid()
    nickname = str(data.get("nickname") or "").strip() or username.strip()
    if len(nickname) > 32 or not nickname.isprintable():
        return error_response("昵称最多 32 个可显示字符", 400)
    with card_binding_lock():
        folder, info = _find_room_by_invite_token(token)
        if not folder or not valid(info):
            return invalid()

        def enroll(uid):
            info.setdefault("members", []).append(dict(
                user_id=uid, username=username.strip(), role="USER", room_role=ROOM_ROLE_MEMBER,
                status=ROOM_MEMBER_ACTIVE, is_active=True, avatar="", joined_at=_timestamp()))
            consume(info)
            save_room_info(folder, info, invitation_change=True)

        ok, msg, _ = manager.register(username, password, email, True, ip,
                                      nickname=nickname, enroll=enroll)
        if not ok:
            return error_response(msg, 400, msg)
        session.pop("register_invitation", None)
        return success_response({"room_id": info["id"]}, msg, 201)

def disconnect_devices(uid):
    socket = current_app.extensions.get("socketio")
    if socket:
        for sid in list(current_app.config.get("ACTIVE_SOCKET_SESSIONS", {}).get(str(uid), ())):
            socket.emit("session_expired", room=sid)
            socket.server.disconnect(sid, namespace="/")

def install(app):
    app.config["INVITE_ONLY"] = True

    @app.before_request
    def check_access():
        from trpg_server.room_ops.storage import _find_room, _find_room_by_invite_token
        from trpg_server.room_ops.access import _can_access
        if request.path == "/" and "invite" in request.args:
            token = request.args["invite"]
            session.pop("register_invitation", None)
            if re.fullmatch(r"[a-zA-Z0-9_-]{16,100}", token) and valid(_find_room_by_invite_token(token)[1]):
                session["register_invitation"] = token
        rule = request.url_rule.rule if request.url_rule else ""
        if not rule.startswith("/api/") or not session.get("user_id"):
            return
        if session.get("must_change_password") and rule not in {
            "/api/auth/login", "/api/auth/logout", "/api/auth/status", "/api/auth/password/change",
            "/api/auth/settings"
        }:
            return error_response("请先修改临时密码。", 403)
        if rule.startswith("/api/auth/"):
            return
        if session.get("role") in ("OWNER", "ADMIN"):
            return
        level = access()
        write = request.method not in ("GET", "HEAD", "OPTIONS")
        if level == "SPECTATOR" and write:
            if rule != "/api/rooms/join" or (request.get_json(silent=True) or {}).get("character_card"):
                return error_response("旁观者只能观看剧情。", 403)
        if level != "HOST" and (rule.endswith("/invite-token") or
                (write and (rule == "/api/rooms" or rule.startswith("/api/scenarios")))):
            return error_response("需要站主授予主持人权限。", 403)
        if rule.startswith("/api/agent"):
            return error_response("请在已加入的房间内使用 AI。", 403)
        if rule == "/api/chat":
            rid = (request.get_json(silent=True) or {}).get("room_id")
            if not rid or not _can_access(_find_room(str(rid))[1] or {}):
                return error_response("请在已加入的房间内使用 AI。", 403)

    @app.put("/api/users/<int:user_id>/access")
    @app.post("/api/users/<int:user_id>/reset-password")
    def manage_access(user_id):
        manager = get_user_manager()
        target = manager.get_user_by_id(user_id)
        if session.get("role") != "OWNER" or not target or target["role"] != "USER":
            return error_response("只有站主可管理普通账号。", 403)
        if request.method == "POST":
            ok, msg, password = manager.force_password_reset(user_id)
            if not ok:
                return error_response(msg, 400)
            disconnect_devices(user_id)
            response, status = success_response({"temporary_password": password})
            response.headers["Cache-Control"] = "no-store"
            return response, status
        level = (request.get_json(silent=True) or {}).get("access")
        if level not in ("HOST", "PLAYER", "SPECTATOR"):
            return error_response("无效身份", 400)
        with manager.db.connect() as db:
            db.execute("INSERT OR REPLACE INTO table_access(user_id, access) VALUES (?,?)", (user_id, level))
        return success_response({"access": level})


def public_policy(info):
    policy = info.get("invitation", {})
    return {k: policy[k] for k in ("expires", "used", "limit", "number") if k in policy} | {
        "protected": bool(policy.get("password_hash"))}


def enable_number(policy, password):
    import secrets
    from werkzeug.security import generate_password_hash
    from trpg_server.room_ops.storage import _iter_room_dirs, _read_room

    existing = {_read_room(folder).get("invitation", {}).get("number") for folder in _iter_room_dirs()}
    while True:
        number = str(100000 + secrets.randbelow(900000))
        if number not in existing:
            policy["number"] = number
            break
    if password:
        policy["password_hash"] = generate_password_hash(password)


def numbered_room(data):
    """Only logged-in players. Both lookup and join count against a per-account budget."""
    from threading import Lock
    from werkzeug.security import check_password_hash
    from trpg_server.room_ops.storage import _iter_room_dirs, _read_room

    missing = (None, None)
    code = str(data.get("room_code") or "").strip()
    password = data.get("room_password", "")
    if not enabled() or not re.fullmatch("[1-9][0-9]{5}", code) or not isinstance(password, str) or len(password) > 64:
        return missing
    lock, attempts = current_app.extensions.setdefault("veil_number_limits", (Lock(), {}))
    with lock:
        now = time.monotonic()
        uid = session["user_id"]
        recent = [t for t in attempts.get(uid, []) if now - t < 60]
        if len(recent) >= 12:
            return missing
        attempts[uid] = recent + [now]
    for folder in _iter_room_dirs():
        info = _read_room(folder)
        policy = info.get("invitation", {})
        if policy.get("number") != code or not valid(info):
            continue
        if policy.get("password_hash") and not check_password_hash(policy["password_hash"], password):
            return missing
        return folder, info
    return missing
