"""Room hosting API."""
from flask import request, session
from trpg_server import room_kp as kp
from trpg_server.room_access import find_active_member, find_room
from trpg_server.room_clock import room_lock
from trpg_server.room_ops.access import _denied, _emit_room_members_changed, _require_login
from trpg_server.room_ops.blueprint import bp
from trpg_server.room_ops.storage import _read_room, _timestamp
from trpg_server.responses import error_response, success_response


@bp.post("/api/rooms/<room_id>/kp/claim", defaults={"action":"claim"})
@bp.post("/api/rooms/<room_id>/kp/requests/<target>/approve", defaults={"action":"approve"})
@bp.post("/api/rooms/<room_id>/kp/requests/<target>/reject", defaults={"action":"reject"})
@bp.post("/api/rooms/<room_id>/kp/step-down", defaults={"action":"step-down"})
@bp.post("/api/rooms/<room_id>/kp/transfer", defaults={"action":"transfer"})
@bp.delete("/api/rooms/<room_id>/kp/seats/<target>", defaults={"action":"remove"})
@bp.post("/api/rooms/<room_id>/kp/release-to-ai", defaults={"action":"release"})
def hosting(room_id, action, target=None):
    login = _require_login()
    if login:
        return login
    directory, _ = find_room(room_id)
    if not directory:
        return error_response("Room not found", 404, "room_missing")
    uid = session["user_id"]
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return error_response("请求格式错误", 400, "invalid_data")
    with room_lock(directory):
        info = _read_room(directory)
        me = find_active_member(info, uid)
        if action in ("claim", "step-down"):
            if not me:
                return _denied(room_id)
        elif not kp.can_manage_kp_seats(info, uid):
            return _denied(room_id)
        if info.get("archived"):
            return error_response("房间已归档，不能修改 KP 席位", 409, "room_archived")
        requests = info.setdefault("kp_requests", [])
        pending = False
        if action in ("transfer", "step-down"):
            target = data.get("transfer_to") or data.get("user_id")
        other = find_active_member(info, target)
        before = [m["user_id"] for m in kp.active_kp_members(info)]
        def invalid():
            return error_response("席位或申请已变动", 409, "invalid_kp_transition")

        if action == "claim":
            if not kp.kp_seat_of(me):
                requests[:] = [r for r in requests if str(r["user_id"]) != str(uid)]
                if kp.is_owner(info, uid) or me.get("room_role") == "admin":
                    kp.grant(directory, info, me)
                else:
                    pending = True
                    requests.append(dict(user_id=uid, username=me["username"], created_at=_timestamp(),
                                         requested_seat="assistant" if kp.primary(info) else "primary"))
        elif action in ("approve", "reject"):
            entry = next((r for r in requests if str(r["user_id"]) == str(target)), None)
            if not entry or not other or kp.kp_seat_of(other):
                return invalid()
            requests.remove(entry)
            if action == "approve":
                kp.grant(directory, info, other)
        elif action == "step-down":
            if not kp.kp_seat_of(me) and not me.get("kp_suspended"):
                return invalid()
            if target and (not kp.is_primary_kp(info, uid) or kp.kp_seat_of(other) != "assistant"):
                return invalid()
            kp.drop(directory, info, me, data.get("restore_card") is True, other)
            if data.get("restore_card") is True:
                me["kp_suspended"] = False
        elif action == "release":
            if not kp.ai_available(info) or not before:
                return invalid()
            for member in kp.active_kp_members(info):
                kp.drop(directory, info, member)
        elif kp.kp_seat_of(other) != "assistant":
            return invalid()
        elif action == "transfer":
            kp.primary(info)["kp_seat"] = "assistant"
            other["kp_seat"] = "primary"
        else:
            kp.drop(directory, info, other)
        kp.save_transition(directory, info)
        _emit_room_members_changed(room_id)
        managers = [info.get("creator_id"), (kp.primary(info) or {}).get("user_id")]
        if pending:
            kp.emit(info, "kp_request", managers, application=requests[-1])
        else:
            active = [m["user_id"] for m in kp.active_kp_members(info)]
            kp.emit(info, "kp_changed", before + managers + [uid, target],
                    active_kp_ids=active, kp_revision=info["kp_revision"])
        return success_response(dict(pending=pending, kp_control=kp.kp_control_of(info),
                                     kp_seat=kp.kp_seat_of(me)), "KP updated")
