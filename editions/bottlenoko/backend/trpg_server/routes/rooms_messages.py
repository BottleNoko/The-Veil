"""房间消息、触发与节点路由：消息读写、剧本触发、角色记录、存档节点。"""
from trpg_server import room_kp as kp
from flask import current_app, request
from flask import session
from trpg_server import room_interlude
from trpg_server.room_ops import joint_turns, reply_quotes, teams
from trpg_server.turn_resume import reply_sources, saved_narration
from trpg_server.agents.trigger_system import find_trigger_definition
from trpg_server.agents.trigger_system import record_trigger
from trpg_server.agents.trigger_system import validate_trigger
from trpg_server.feedback_store import find_message
from trpg_server.feedback_store import feedback_summary
from trpg_server.feedback_store import is_rateable
from trpg_server.feedback_store import is_valid_label
from trpg_server.feedback_store import message_feedback_view
from trpg_server.feedback_store import set_message_feedback
from trpg_server.feedback_store import RECENT_LIMIT as FEEDBACK_RECENT_LIMIT
from trpg_server.feedback_store import SUMMARY_LIMIT as FEEDBACK_SUMMARY_LIMIT
from trpg_server.json_store import read_json
from trpg_server.json_store import write_json_atomic
from trpg_server.logging_config import user_action_text
from trpg_server.media_defaults import normalize_avatar
from trpg_server.responses import error_response
from trpg_server.responses import read_response, success_response
from trpg_server.room_log import log_room_event
from trpg_server.room_ops.access import (
    _can_access,
    _can_manage,
    _denied,
    _find_member,
    _is_active_member,
    _is_elevated,
    _require_login,
)
from trpg_server.room_ops.blueprint import bp
from trpg_server.room_ops.cards import (
    _bounded_int,
    _ensure_character_state,
    _recalculate_character_state,
)
from trpg_server.room_ops.log import logger
from trpg_server.room_ops.storage import (
    _configured_role,
    _find_room,
    _find_room_by_name,
    _get_scenarios_dir,
    _read_messages,
    append_message,
    _timestamp,
    _write_messages,
    _write_room,
)
from trpg_server.room_ops.views import _room_summary
from trpg_server.room_ops.visibility import filter_payload_messages, visible_messages, visible_page
from trpg_server.scenario_store import load_scenario_by_id
from trpg_server.security import safe_join
from uuid import uuid4
import time

@bp.route("/api/rooms/<room_id>/messages", methods=["GET"])
def get_room_messages(room_id):
    login_error = _require_login()
    if login_error:
        return login_error

    room_dir, info = _find_room(room_id)
    if not room_dir:
        return error_response("Room not found", 404, "Room not found")
    if not _can_access(info):
        return _denied(room_id)

    limit = request.args.get("message_limit", type=int)
    if limit is None:
        data = visible_messages(room_dir, info, session["user_id"])
    else:
        data = visible_page(room_dir, info, session["user_id"], limit, request.args.get("before_message"))
        if data is None:
            return error_response("消息记录已改变，请刷新房间", 409, "stale_cursor")
    return read_response(data, "Room messages loaded successfully", compress=limit is not None)


@bp.route("/api/rooms/<room_id>/messages", methods=["POST"])
def create_room_message(room_id):
    login_error = _require_login()
    if login_error:
        return login_error

    room_dir, info = _find_room(room_id)
    if not room_dir:
        return error_response("Room not found", 404, "Room not found")
    if not _can_access(info):
        return _denied(room_id)

    data = request.get_json(silent=True) or {}
    content = str(data.get("content", "")).strip()
    if not content:
        return error_response("Please provide message content", 400, "No message content")

    from trpg_server.room_clock import room_lock
    with room_lock(room_dir):
        from trpg_server.room_ops.storage import _read_room
        info = _read_room(room_dir)
        member = _find_member(info, user_id=session["user_id"], active_only=True)
        from trpg_server.room_identity import watching
        if not member or watching(member):
            return _denied(room_id)
        message_type = str(data.get("type") or "player")
        # 同一角色不能同时被 AI 与真人操作：托管期间只允许 AI 回合写入，
        # 真人必须先收回控制权再发言。AI 回合由服务端直接落库，不走本路由。
        from trpg_server.room_ops.ai_players import ai_controlled

        # A forged trigger in chat must not become a public handout receipt in the guide.
        if message_type == "trigger" and kp.is_human_kp_mode(info):
            return error_response("请通过场景资料发放", 403, "use_scenario_trigger")
        if message_type == "kp" and not kp.is_room_kp(info, session["user_id"]):
            return _denied(room_id)
        if message_type == "ai_reply":
            from trpg_server.turn_resume import pending_narration
            meta = data.get("metadata") or {}
            data = pending_narration(info, meta.get("aiRequestId") if isinstance(meta, dict) else None, content)
            if data is None:
                return _denied(room_id)
            message_type, content = data["type"], data["content"]
        if message_type == "player" and ai_controlled(member) and not kp.kp_seat_of(member):
            return error_response(
                "该角色当前由 AI 托管，请先收回控制权再发言",
                409,
                "ai_controlled",
            )
        metadata = dict(data["metadata"]) if isinstance(data.get("metadata"), dict) else {}
        if kp.is_human_kp_mode(info):
            # Top-level privacy flags would be discarded when constructing the stored row.
            # Never turn a private submission into public context for a later analysis.
            if not kp.public_payload({**data, "metadata": {}}):
                return error_response("请通过手册收发私密内容", 400, "private_message")
            for key in ("voice", "voice_segments"):
                metadata.pop(key, None)  # Only the guarded voice action may stamp a message.
            for key in ("ooc", "command"):
                if data.get(key):
                    metadata[key] = True
            if message_type == "player" and kp.is_room_kp(info, member["user_id"]):
                metadata["ooc"] = True  # A seated keeper's player card is suspended.
        teams.mark_message(metadata, info, member if message_type in ("player", "kp") else None)
        # Only the server publication paths can attest a full-room release or
        # bind a private scene handout to the receiving card.
        metadata.pop("room_publication", None)
        metadata.pop("scene_receipt", None)
        if message_type == "trigger":
            # Legacy chat relays also use a null sender. They cannot attest delivery.
            metadata["room_publication"] = False
        metadata.pop("reply_quotes", None)
        if message_type == "kp":
            metadata.pop("reply_to_name", None)
            mode = metadata.setdefault("kp_speak_mode", "narrator")
            if mode not in ("narrator", "npc") or (mode == "npc" and not metadata.get("npc_id")):
                return error_response("请指定 NPC", 400, "invalid_kp_speaker")
            if mode == "npc":
                from trpg_server.agents.narrative.state_store import load_narrative_state
                npc = load_narrative_state(room_dir).get("npc_state", {}).get(str(metadata["npc_id"]), {})
                data["sender_name"] = str(data.get("sender_name") or npc.get("public_name") or "神秘人")[:64]
        else:
            metadata.pop("kp_speak_mode", None)
            metadata.pop("npc_id", None)
        metadata.pop("speaker_character", None)
        if message_type == "player" and metadata.get("chat_target") == "kp":
            character = (member.get("character_card") or {}).get("name")
            if character:
                metadata["speaker_character"] = str(character).strip()[:64]
        message = {
            "id": uuid4().hex,
            "type": message_type,
            "sender_id": member["user_id"],
            "sender_name": member["username"],
            "avatar": member.get("avatar", ""),
            "content": content,
            "time": data.get("time") or time.strftime("%H:%M"),
            "created_at": _timestamp(),
            "metadata": metadata,
        }
        if message["type"] == "kp":
            role = _configured_role((message.get("metadata") or {}).get("roleId") or data.get("role_id") or "kp")
            message["sender_id"] = None
            message["sender_name"] = data.get("sender_name") or role.get("name") or "KP"
            message["avatar"] = normalize_avatar(data.get("avatar") or role.get("avatar"))
        elif message["type"] == "dice":
            message["sender_id"] = None
            message["sender_name"] = data.get("sender_name", "骰娘")
            message["avatar"] = ""
        elif message["type"] == "system":
            message["sender_id"] = None
            message["sender_name"] = data.get("sender_name", "系统")
            message["avatar"] = ""
        elif message["type"] == "trigger":
            message["sender_id"] = None
            message["sender_name"] = data.get("sender_name") or "触发器"
            message["avatar"] = normalize_avatar(data.get("avatar"))

        if kp.sealed_message(message):
            return error_response("请通过手册收发私密内容", 400, "private_message")
        bag_request = message_type == "player" and kp.is_human_kp_mode(info) and content.startswith("【背包】")
        if bag_request:
            if info.get("archived"):
                return error_response("房间已归档", 409, "room_archived")
            from trpg_server.keeper_actions import bind_bag
            bind_bag(room_dir, info, message)
        sources = reply_sources(room_id, message) if message_type == "kp" else None
        if sources:
            reply_quotes.save_reply(room_dir, message, sources)
        else:
            append_message(room_dir, message)
        _write_room(room_dir, info)
        if bag_request or (message_type == "kp" and kp.is_human_kp_mode(info) and kp.public_dialogue(message)):
            from trpg_server.keeper_extensions import announce
            announce(info)
        if message_type == "kp":
            saved_narration(room_dir, info, message)
        if kp.is_human_kp_mode(info) and kp.public_payload(data):
            try:
                from trpg_server.keeper_bookkeeper import schedule_auto
                schedule_auto(room_dir, info, member, message)
            except Exception:
                logger.warning("Unable to schedule bookkeeping for room %s", room_id)

    log_room_event(
        room_dir,
        user_action_text(session.get("username"), "发送了房间消息"),
        actor=session.get("username"),
        room_id=room_id,
        logger_=logger,
        用户ID=session.get("user_id"),
        类型=message["type"],
        内容长度=len(content),
    )
    if data.get("collect_actions") is True:
        from trpg_server.room_clock import room_lock
        with room_lock(room_dir):
            _, info = _find_room(room_id)
            current = _find_member(info, user_id=session["user_id"], active_only=True)
            window = joint_turns.enroll(room_id, info, current, message, room_dir) if current else None
        if window:
            message = {**message, "joint_window": window}
            if window["reading"]:
                joint_turns.notify_readers(room_id)
    return success_response(message, "Room message saved successfully", 201)


@bp.route("/api/rooms/<room_id>/reading", methods=["GET", "POST"])
def room_reading(room_id):
    login_error = _require_login()
    if login_error:
        return login_error
    directory, info = _find_room(room_id)
    uid = session.get("user_id")
    if not directory or not _can_access(info) or not _find_member(info, user_id=uid, active_only=True):
        return _denied(room_id)
    if info.get("archived") or info.get("ai_kp_enabled") is False:
        return success_response({"active": False})
    data = {}
    if request.method == "POST":
        data = request.get_json(silent=True)
        if (not isinstance(data, dict) or data.get("action") not in ("ready", "extend")
                or not isinstance(data.get("id"), str)):
            return error_response("无效的阅读操作", 400)
    state = joint_turns.reading_status(room_id, info, uid, token=data.get("id"), action=data.get("action"))
    if state is None:
        return error_response("本轮阅读已结束", 409, "reading_ended")
    if data:
        joint_turns.notify_readers(room_id)
    return success_response(state)


@bp.route("/api/rooms/<room_id>/joint-turns/<batch_id>/<message_id>", methods=["POST"])
def poll_joint_turn(room_id, batch_id, message_id):
    login_error = _require_login()
    if login_error:
        return login_error
    directory, info = _find_room(room_id)
    uid = session.get("user_id")
    if (not directory or not _can_access(info) or info.get("archived")
            or not _find_member(info, user_id=uid, active_only=True)):
        return _denied(room_id)
    result = joint_turns.poll(room_id, info, uid, batch_id, message_id,
                              (request.get_json(silent=True) or {}).get("advance") is True, directory)
    if result is None:
        return error_response("Action window unavailable", 404, "行动等待已过期")
    return success_response(result, "Action status")


@bp.route("/api/rooms/<room_id>/messages/<message_id>/feedback", methods=["GET"])
def get_message_feedback(room_id, message_id):
    """读取当前玩家对这条 KP 回复的评价 + 四个标签的聚合计数。"""
    login_error = _require_login()
    if login_error:
        return login_error

    room_dir, info = _find_room(room_id)
    if not room_dir:
        return error_response("Room not found", 404, "Room not found")
    if not _can_access(info):
        return _denied(room_id)

    message_error = _rateable_message_error(room_dir, message_id)
    if message_error:
        return message_error
    return success_response(
        message_feedback_view(room_dir, message_id, session.get("user_id")),
        "Message feedback loaded successfully",
    )


@bp.route("/api/rooms/<room_id>/messages/<message_id>/feedback", methods=["POST"])
def rate_message_feedback(room_id, message_id):
    """给单条 KP 回复打分：``label`` 为空表示取消自己的评价（后写覆盖）。"""
    login_error = _require_login()
    if login_error:
        return login_error

    room_dir, info = _find_room(room_id)
    if not room_dir:
        return error_response("Room not found", 404, "Room not found")
    if not _can_access(info):
        return _denied(room_id)

    data = request.get_json(silent=True) or {}
    label = data.get("label")
    if label not in (None, "") and not is_valid_label(label):
        return error_response("Invalid feedback label", 400, "Invalid label")

    message_error = _rateable_message_error(room_dir, message_id)
    if message_error:
        return message_error
    view = set_message_feedback(room_dir, message_id, session.get("user_id"), label)
    return success_response(view, "Message feedback saved successfully")


@bp.route("/api/rooms/<room_id>/feedback/summary", methods=["GET"])
def get_room_feedback_summary(room_id):
    """房间级回复反馈汇总（房主 / 房管）：只统计最近 ``limit`` 条评价。"""
    login_error = _require_login()
    if login_error:
        return login_error

    room_dir, info = _find_room(room_id)
    if not room_dir:
        return error_response("Room not found", 404, "Room not found")
    if not _can_access(info):
        return _denied(room_id)
    # 汇总只给房间管理者看：玩家端连反馈分布都不该拿到，避免被解读成「谁被投诉」。
    if not _can_manage(info):
        return _denied(room_id)

    limit = _bounded_int(request.args.get("limit"), 1, FEEDBACK_RECENT_LIMIT, FEEDBACK_SUMMARY_LIMIT)
    return success_response(
        feedback_summary(room_dir, limit),
        "Room feedback summary loaded successfully",
    )


def _rateable_message_error(room_dir, message_id):
    """校验消息属于本房间且是可评价的 KP 回复；合法时返回 ``None``。"""
    message = find_message(room_dir, message_id)
    if not message:
        return error_response("Message not found", 404, "Message not found")
    if not is_rateable(message):
        return error_response(
            "Only KP replies can be rated", 400, "Message not rateable"
        )
    return None


@bp.route("/api/rooms/<room_id>/triggers", methods=["POST"])
def trigger_room_scenario(room_id):
    login_error = _require_login()
    if login_error:
        return login_error

    room_dir, info = _find_room(room_id)
    if not room_dir:
        return error_response("Room not found", 404, "Room not found")
    if not _can_access(info):
        return _denied(room_id)
    from trpg_server.room_clock import room_lock
    with room_lock(room_dir):
        from trpg_server.room_ops.storage import _read_room
        info = _read_room(room_dir)
        if not kp.is_room_kp(info, session["user_id"]):
            return _denied(room_id)

        if info.get("archived"):
            return error_response("房间已归档，不能发放场景资料", 409, "room_archived")
        data = request.get_json(silent=True) or {}
        trigger_id = data.get("trigger_id")
        if trigger_id in (None, ""):
            return error_response("Please provide trigger id", 400, "No trigger id")

        scenarios_dir = _get_scenarios_dir()
        from trpg_server.scenario_store import build_trigger_message, find_trigger_by_id, load_scenario_by_id

        _, scenario = load_scenario_by_id(scenarios_dir, info.get("scenario_id"), scenario_version=info.get("scenario_version"))
        if not scenario:
            return error_response("Scenario not found", 404, "Scenario not found")

        room_state = read_json(room_dir / "state.json", default={})
        new_trigger = find_trigger_definition(scenario, str(trigger_id))
        if new_trigger:
            # The destination of this endpoint is always public room chat.
            validation = validate_trigger(str(trigger_id), {**(room_state if isinstance(room_state, dict) else {}), "scenario_version": info.get("scenario_version")}, scenario, audience="player")
            if not validation.get("ok"):
                logger.info("trigger_rejected room_id=%s trigger_id=%s reason=%s", room_id, trigger_id, validation.get("reason"))
                return error_response("Trigger condition is not satisfied", 409, validation.get("reason", "Trigger rejected"))
            trigger_message = attachment_trigger_message(validation["trigger"], trigger_id)
        else:
            if (find_trigger_by_id(scenario, trigger_id) or {}).get("visibility") == "kp_only":
                return error_response("仅 KP 可见的资料不能公开发放", 409, "visibility_denied")
            trigger_message = build_trigger_message(scenario, trigger_id)
        if not trigger_message:
            return error_response("Trigger not found", 404, "Trigger not found")

        message = publish_room_trigger(room_dir, info, trigger_id, trigger_message, data, bool(new_trigger))
        if kp.is_human_kp_mode(info):
            from trpg_server import keeper_extensions
            keeper_extensions.announce(info)
    return success_response(message, "Trigger executed successfully", 201)


def attachment_trigger_message(trigger, trigger_id):
    attachments = trigger.get("attachments", [])
    contents = []
    for attachment in attachments:
        resource = attachment.get("resourceRef") or {}
        if resource.get("content"):
            contents.append(str(resource["content"]))
        elif resource.get("url"):
            contents.append(f"[{resource.get('alt')}]({resource.get('url')})")
    return {"sender_name": trigger.get("text") or f"触发器{trigger_id}", "content": "\n\n".join(contents), "metadata": {"trigger_id": trigger_id, "content_mode": "attachment"}}


def publish_room_trigger(room_dir, info, trigger_id, trigger_message, data, new_trigger):
    """Caller holds room_lock and has validated the seat, audience and trigger."""
    room_id = str(info["id"])
    message = {
        "id": uuid4().hex,
        "type": "trigger",
        "sender_id": None,
        "sender_name": trigger_message.get("sender_name", "触发器"),
        "avatar": normalize_avatar(trigger_message.get("avatar")),
        "content": trigger_message.get("content", ""),
        "time": data.get("time") or time.strftime("%H:%M"),
        "created_at": _timestamp(),
        "metadata": {**trigger_message.get("metadata", {}), "room_publication": True},
    }
    if kp.is_human_kp_mode(info):
        # The legacy renderer can use a secret keyword as fallback Markdown alt text.
        meta = message["metadata"]
        meta.pop("trigger_condition", None)
        meta.pop("trigger_keyword", None)
        if meta.get("content_mode") in ("image", "file") and meta.get("asset_url"):
            label = str(meta.get("trigger_name") or "场景资料").replace("[", "［").replace("]", "］")
            prefix = "!" if meta["content_mode"] == "image" else ""
            message["content"] = f'{prefix}[{label}]({meta["asset_url"]})'
    append_message(room_dir, message)
    _write_room(room_dir, info)
    if new_trigger:
        record_trigger(room_dir, str(trigger_id), reason=str(data.get("reason") or "manual trigger"))
    if data.get("notify_room") is True:
        socket = current_app.extensions.get("socketio")
        if socket:
            socket.emit("room_messages_changed", {"room_id": room_id}, room=room_id)
    log_room_event(
        room_dir,
        user_action_text(session.get("username"), "触发了场景触发器"),
        actor=session.get("username"),
        room_id=room_id,
        logger_=logger,
        用户ID=session.get("user_id"),
        触发器ID=trigger_id,
    )
    return message


@bp.route("/api/rooms/<room_id>/character-records", methods=["POST"])
def create_character_record(room_id):
    login_error = _require_login()
    if login_error:
        return login_error

    room_dir, info = _find_room(room_id)
    return _create_character_record_for_room(room_dir, info)


def _record_write_error(room_id, info):
    from trpg_server.room_identity import watching

    if not info or info.get("id") != room_id or not _can_access(info):
        return _denied(room_id)
    if watching(_find_member(info, user_id=session["user_id"], active_only=True)):
        return _denied(room_id)
    if info.get("archived"):
        return error_response("房间已归档", 409, "room_archived")


def _create_character_record_for_room(room_dir, info):
    from trpg_server.room_clock import room_lock
    from trpg_server.room_ops.storage import _read_room

    if not room_dir or not info:
        return error_response("Room not found", 404, "Room not found")
    if not _can_access(info):
        return _denied(info["id"])
    # 两个入口都在房间锁内重新确认成员资格，避免写回旧成员列表。
    with room_lock(room_dir):
        fresh = _read_room(room_dir)
        return _record_write_error(info["id"], fresh) or _record_character_change(room_dir, fresh)


def _record_character_change(room_dir, info):
    from trpg_server.room_identity import watching

    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return error_response("Invalid record", 400, "Invalid record")
    record_type = str(data.get("type", "")).strip().lower()
    if record_type not in {"damage", "san", "skill", "item"}:
        return error_response("Invalid record type", 400, "Invalid record type")

    target = _find_member(info, user_id=data.get("user_id"), username=data.get("username"), active_only=True)
    if not target:
        return error_response("Player not found in room", 404, "Player not found in room")
    # 真人主持模式只有在席 KP 可代记，其他模式沿用房主和房管权限。
    uid = session["user_id"]
    if (watching(target) or target.get("kp_seat") or
            (str(target["user_id"]) != str(uid) and not kp.is_room_kp(info, uid))):
        return _denied(info["id"])
    if not target.get("character_card"):
        return error_response("Player has no bound character card", 400, "No bound character card")

    value = _bounded_int(data.get("value"), 1, 999, 1)
    reason = str(data.get("reason") or "未知").strip() or "未知"
    state = _ensure_character_state(target)
    record = {
        "id": uuid4().hex,
        "type": record_type,
        "value": value,
        "reason": reason[:200],
        "created_at": _timestamp(),
        "created_by": session.get("user_id"),
        "created_by_name": session.get("username", "user"),
    }

    if record_type == "damage":
        from trpg_server.room_ops.cards import apply_injury, hero_in_combat
        if hero_in_combat(room_dir, target):
            return error_response("参战英雄请在战斗中结算伤害", 409, "combat_active")
        apply_injury(target, state, value, record)
    elif record_type == "san":
        state["current_san"] = max(0, state["current_san"] - value)
        if isinstance(target.get("character_card"), dict):
            target["character_card"]["currentSan"] = state["current_san"]
            target["character_card"]["current_san"] = state["current_san"]
        record["san_after"] = state["current_san"]
        state["sanity_records"].insert(0, record)
    else:
        # skill / item change records (e.g. 技能增减、获得物品) feed the
        # "其他变化" line of the participating-module record on the player card.
        record["target"] = str(data.get("target") or record.get("name") or "").strip()[:80]
        record["change"] = str(data.get("change") or data.get("operation") or data.get("action") or "").strip()[:40] or "变化"
        record["amount"] = data.get("amount")
        collection = "skill_changes" if record_type == "skill" else "item_changes"
        state.setdefault(collection, []).insert(0, record)

    _write_room(room_dir, info)
    log_room_event(
        room_dir,
        user_action_text(session.get("username"), "记录了角色状态变化"),
        actor=session.get("username"),
        room_id=info.get("id"),
        logger_=logger,
        用户ID=session.get("user_id"),
        类型=record_type,
        目标玩家=target.get("username"),
        数值=value,
        原因=reason,
    )
    return success_response({"member": target, "record": record}, "Character record created", 201)

@bp.route("/api/rooms/by-name/<path:room_name>/character-records", methods=["POST"])
def create_character_record_by_room_name(room_name):
    login_error = _require_login()
    if login_error:
        return login_error

    room_dir, info = _find_room_by_name(room_name)
    return _create_character_record_for_room(room_dir, info)

@bp.route("/api/rooms/<room_id>/character-records/<record_id>", methods=["DELETE"])
def delete_character_record(room_id, record_id):
    login_error = _require_login()
    if login_error:
        return login_error

    room_dir, info = _find_room(room_id)
    if not room_dir:
        return error_response("Room not found", 404, "Room not found")
    from trpg_server.room_clock import room_lock
    from trpg_server.room_ops.storage import _read_room

    with room_lock(room_dir):
        return _delete_record_locked(room_id, room_dir, _read_room(room_dir), record_id)


def _delete_record_locked(room_id, room_dir, info, record_id):
    error = _record_write_error(room_id, info)
    if error:
        return error
    if not _is_elevated():
        return _denied(room_id)

    for member in info.get("members", []):
        state = _ensure_character_state(member)
        for collection_name in ("injury_records", "sanity_records", "skill_changes", "item_changes"):
            records = state.get(collection_name, [])
            next_records = [record for record in records if record.get("id") != record_id]
            if len(next_records) != len(records):
                state[collection_name] = next_records
                _recalculate_character_state(state)
                _write_room(room_dir, info)
                log_room_event(
                    room_dir,
                    user_action_text(session.get("username"), "删除了角色状态记录"),
                    actor=session.get("username"),
                    room_id=room_id,
                    logger_=logger,
                    用户ID=session.get("user_id"),
                    记录ID=record_id,
                )
                return success_response({"member": member}, "Character record deleted")

    return error_response("Record not found", 404, "Record not found")

@bp.route("/api/rooms/<room_id>/nodes", methods=["GET"])
def list_room_nodes(room_id):
    login_error = _require_login()
    if login_error:
        return login_error

    room_dir, info = _find_room(room_id)
    if not room_dir:
        return error_response("Room not found", 404, "Room not found")
    if not _can_access(info):
        return _denied(room_id)

    nodes_dir = room_dir / "nodes"
    nodes = []
    for node_file in nodes_dir.glob("*.json") if nodes_dir.exists() else []:
        if node_file.name == "autosave.json":
            continue
        node = read_json(node_file, default={})
        nodes.append(
            {
                "filename": node_file.name,
                "created_at": node.get("created_at", ""),
                "message_count": len(node.get("messages", [])),
                "automatic": bool(node.get("automatic")),
            }
        )
    nodes.sort(key=lambda item: item["created_at"], reverse=True)
    return success_response({"info": _room_summary(info), "nodes": nodes}, "Room nodes loaded successfully")

@bp.route("/api/rooms/<room_id>/nodes", methods=["POST"])
def create_room_node(room_id):
    login_error = _require_login()
    if login_error:
        return login_error

    room_dir, info = _find_room(room_id)
    if not room_dir:
        return error_response("Room not found", 404, "Room not found")
    if not _can_access(info):
        return _denied(room_id)

    from trpg_server.room_clock import room_lock
    with room_lock(room_dir):
        from trpg_server.room_ops.storage import _read_room
        info = _read_room(room_dir)
        from trpg_server.agents.room_state import node_state
        timestamp = int(time.time() * 1000)
        node = {
            "filename": f"{timestamp}.json",
            "created_at": _timestamp(),
            "automatic": False,
            # 节点文件保留全量消息（供房主/管理员回溯），但响应只回当前查看者
            # 可见的部分，避免玩家用回档接口拿到别人的定向道具卡（B2）。
            "messages": _read_messages(room_dir),
            "state": node_state(room_dir),
        }
        write_json_atomic(room_dir / "nodes" / node["filename"], node)
    log_room_event(
        room_dir,
        user_action_text(session.get("username"), "创建了房间回档节点"),
        actor=session.get("username"),
        room_id=room_id,
        logger_=logger,
        用户ID=session.get("user_id"),
        文件=node["filename"],
    )
    return success_response(
        filter_payload_messages(node, info), "Room node created successfully", 201
    )

@bp.route("/api/rooms/<room_id>/nodes/<node_filename>", methods=["GET"])
def get_room_node(room_id, node_filename):
    login_error = _require_login()
    if login_error:
        return login_error

    room_dir, info = _find_room(room_id)
    if not room_dir:
        return error_response("Room not found", 404, "Room not found")
    if not _can_access(info):
        return _denied(room_id)

    node_file = safe_join(room_dir / "nodes", node_filename)
    if not node_file.exists():
        return error_response("Room node not found", 404, "Room node not found")
    node = read_json(node_file, default={})
    return success_response(
        filter_payload_messages(node, info), "Room node loaded successfully"
    )

@bp.route("/api/rooms/<room_id>/nodes/<node_filename>/restore", methods=["POST"])
def restore_room_node(room_id, node_filename):
    login_error = _require_login()
    if login_error:
        return login_error

    room_dir, info = _find_room(room_id)
    if not room_dir:
        return error_response("Room not found", 404, "Room not found")
    if not _can_access(info):
        return _denied(room_id)
    if room_interlude.is_active(info):
        return error_response("Interlude is active", 409, "幕间期间不能回溯存档节点")

    node_file = safe_join(room_dir / "nodes", node_filename)
    if not node_file.exists():
        return error_response("Room node not found", 404, "Room node not found")

    from trpg_server.room_clock import room_lock
    with room_lock(room_dir):
        from trpg_server.room_ops.storage import _read_room
        info = _read_room(room_dir)
        node = read_json(node_file, default={"messages": []})
        if isinstance(node.get("state"), dict):
            restored_state = dict(node["state"])
            restored_state.pop("keeper_extensions", None)
            current = read_json(room_dir / "state.json", default={})
            if isinstance(current, dict) and current.get("keeper_extensions"):
                # Member inventory does not rewind. Keep its receipts and the live shared notes.
                restored_state["keeper_extensions"] = current["keeper_extensions"]
            write_json_atomic(room_dir / "state.json", restored_state)
        if kp.is_human_kp_mode(info):
            cursor = info.get("ai_history_synced_message_id")
            restored = node.get("messages", [])
            if cursor and not any(row.get("id") == cursor for row in restored):
                info["ai_history_synced_message_id"] = restored[-1].get("id") if restored else None
        _write_messages(room_dir, node.get("messages", []))
        # Saved nodes restore messages independently of the KP's rolling history.
        info["dialogue_epoch"] = uuid4().hex
        kp.save_transition(room_dir, info)
        if kp.is_human_kp_mode(info):
            kp.emit(info, "keeper_changed", [m["user_id"] for m in kp.active_kp_members(info)])
            kp.emit(info, "book_changed", [m["user_id"] for m in info["members"] if _is_active_member(m)])
    log_room_event(
        room_dir,
        user_action_text(session.get("username"), "恢复了房间回档节点"),
        actor=session.get("username"),
        room_id=room_id,
        logger_=logger,
        用户ID=session.get("user_id"),
        文件=node_filename,
    )
    return success_response(
        filter_payload_messages(node, info), "Room node restored successfully"
    )

@bp.route("/api/rooms/<room_id>/nodes/<node_filename>", methods=["DELETE"])
def delete_room_node(room_id, node_filename):
    login_error = _require_login()
    if login_error:
        return login_error

    room_dir, info = _find_room(room_id)
    if not room_dir:
        return error_response("Room not found", 404, "Room not found")
    if not _can_manage(info):
        return _denied(room_id)

    node_file = safe_join(room_dir / "nodes", node_filename)
    if node_file.exists():
        node_file.unlink()
    log_room_event(
        room_dir,
        user_action_text(session.get("username"), "删除了房间回档节点"),
        actor=session.get("username"),
        room_id=room_id,
        logger_=logger,
        用户ID=session.get("user_id"),
        文件=node_filename,
    )
    return success_response(message="Room node deleted successfully")
