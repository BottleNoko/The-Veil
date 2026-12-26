"""In-process, session-bound replay for a single threaded-worker Flask deployment."""
import time
from threading import Lock
from uuid import uuid4

from flask import current_app, g, jsonify, session
from trpg_server.responses import error_response, success_response
from trpg_server.room_access import can_access, find_active_member, find_room
from trpg_server.security import SESSION_TOKEN_KEY

_lock = Lock()
_TTL = 900
_LIMIT = 128
_UNPUBLISHED = object()


def _public_reply(rid, request_id, data, sources, result, started, epoch):
    """Commit public dice and narration together, even if the POST client went offline.

    Only the original successful request can enter this path. Openings, direct or
    recipient-limited payloads and special tools retain their existing UI paths.
    """
    if (not sources or not sources.answer or not result.get("success") or result.get("error")
            or result.get("direct_message") or result.get("direct_messages")
            or data.get("prop_id") or data.get("scenario_start") or data.get("world_override")
            or (data.get("role_id") or "kp") != "kp"):
        return None
    tools = result.get("tool_messages") or []
    for tool in tools:
        if not isinstance(tool, dict) or tool.get("type") != "dice" or not tool.get("content"):
            return None
        meta = tool.get("metadata") or {}
        if (not isinstance(meta, dict) or meta.get("check_type") != "room"
                or any(k in meta for k in ("private", "revealed_to", "target_role", "prop_id"))):
            return None

    from trpg_server.media_defaults import normalize_avatar
    from trpg_server.room_clock import room_lock
    from trpg_server.room_mode import ai_kp_enabled
    from trpg_server.room_ops.storage import _configured_role, _read_messages, _timestamp, _write_messages

    directory, _ = find_room(rid)
    if not directory:
        return error_response("房间不存在", 404)
    role = _configured_role("kp")
    now = _timestamp()
    common = {"sender_id": None, "time": time.strftime("%H:%M"), "created_at": now}
    posted = [dict(common, id=uuid4().hex, type="dice", sender_name=tool.get("sender_name") or "骰娘",
                   avatar="", content=tool["content"], metadata=tool["metadata"]) for tool in tools]
    with room_lock(directory):
        _, info = find_room(rid)
        if not find_active_member(info, session.get("user_id")):
            return error_response("房间成员资格已变更", 403)
        if info.get("archived") or info.get("dialogue_epoch") != epoch:
            return error_response("房间已归档或回档，请确认当前记录", 409)
        if not ai_kp_enabled(info):
            return error_response("房间已关闭 AI 主持人", 409)
        messages = _read_messages(directory)
        quotes = sources.quotes(messages)
        if not quotes:
            return error_response("原发言已改变，无法发布此回复", 409)
        meta = {
            "processingTime": round(time.monotonic() - started), "roleId": "kp",
            "aiRequestId": request_id, "senderName": role.get("name") or "KP",
            "tokenCount": result.get("token_count"), "promptTokens": result.get("prompt_tokens"),
            "completionTokens": result.get("completion_tokens"), "cachedTokens": result.get("cached_tokens"),
            "cacheHitRate": result.get("cache_hit_rate"), "cacheKey": result.get("cache_key"),
            "knowledgeUsage": result.get("knowledge_usage"), "reply_quotes": quotes,
            "reply_to_name": "、".join(dict.fromkeys(q["character"] or q["sender"] for q in quotes)),
        }
        voice = result.get("voice")
        if isinstance(voice, dict):
            meta.update(voice=voice, voice_segments=voice.get("segments", []))
        posted.append(dict(common, id=uuid4().hex, type="kp", sender_name=meta["senderName"],
                           avatar=normalize_avatar(role.get("avatar")), content=sources.answer, metadata=meta))
        response = jsonify({**result, "posted_messages": posted})
        _write_messages(directory, [*messages, *posted])
    socket = current_app.extensions.get("socketio")
    if socket:
        try:
            for message in posted:
                socket.emit("new_message", {"room_id": rid, "message": message}, room=rid)
        except Exception:
            current_app.logger.exception("Public turn saved, live delivery unavailable")
    return response


def reply_sources(room_id, message):
    """Match only a successful answer from this room, account and browser session."""
    meta = message.get("metadata")
    request_id = meta.get("aiRequestId") if isinstance(meta, dict) else None
    if not isinstance(request_id, str) or not request_id:
        return None
    key = (session.get("user_id"), session.get(SESSION_TOKEN_KEY), str(room_id), request_id)
    with _lock:
        entry = current_app.extensions.get("veil_turns", {}).get(key)
        if not entry or time.monotonic() - entry[0] > _TTL:
            return None
        sources = entry[3]
    if sources and sources.answer and sources.answer == str(message.get("content") or "").strip():
        return sources
    return None


def run_once(data, generate):
    rid = str(data.get("room_id") or "")
    request_id = str(data.get("ai_request_id") or "")
    resume = data.get("resume_only") is True
    if not rid or not request_id or len(request_id) > 120:
        if resume:
            return error_response("缺少原请求编号", 400)
        return generate()
    key = (session.get("user_id"), session.get(SESSION_TOKEN_KEY), rid, request_id)
    with _lock:
        entries = current_app.extensions.setdefault("veil_turns", {})
        now = time.monotonic()
        for k, item in list(entries.items()):
            if item is not None and now - item[0] > _TTL:
                del entries[k]
        existing = key in entries
        if existing:
            cached = entries[key]
        elif resume:
            return error_response("原请求已过期或未送达，请检查房间记录。", 410)
        else:
            if len(entries) >= _LIMIT:
                oldest = min((k for k in entries if entries[k] is not None),
                             key=lambda k: entries[k][0], default=None)
                if oldest is None:
                    return error_response("请求队列已满，请稍后再试", 429)
                del entries[oldest]
            entries[key] = None
    if existing:
        _, info = find_room(rid)
        if not info or not can_access(info, session["user_id"], session.get("role")):
            return error_response("无法恢复此房间的请求", 403)
        if cached is None:
            return success_response(message="主持人仍在生成回复", status=202)
        _, body, status, _, posted_epoch = cached
        if posted_epoch is not _UNPUBLISHED:
            if not find_active_member(info, session["user_id"]):
                return error_response("房间成员资格已变更", 403)
            if info.get("dialogue_epoch") != posted_epoch:
                return error_response("房间已回档，请查看当前记录", 409)
        return current_app.response_class(body, status=status, mimetype="application/json",
                                          headers={"Cache-Control": "no-store"})
    g.kp_sources = None
    sources = None
    posted_epoch = _UNPUBLISHED
    try:
        publish = data.get("publish_reply") is True
        epoch = (find_room(rid)[1] or {}).get("dialogue_epoch") if publish else None
        response = current_app.make_response(generate())
        if response.status_code == 200 and g.kp_sources and response.is_json:
            sources = g.kp_sources
            result = response.get_json() or {}
            sources.answer = str(result.get("content") or "").strip()
            if publish:
                committed = _public_reply(rid, request_id, data, sources, result, now, epoch)
                if committed is not None:
                    response = current_app.make_response(committed)
                    if response.status_code == 200:
                        posted_epoch = epoch
        body, status = response.get_data(), response.status_code
        if status != 200:
            sources = None
        response.headers["Cache-Control"] = "no-store"
        return response
    except BaseException:
        body, status = b'{"success":false,"message":"Interrupted turn"}', 500
        raise
    finally:
        with _lock:
            entries[key] = (time.monotonic(), body, status, sources, posted_epoch)
