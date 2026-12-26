"""In-process, session-bound replay for a single threaded-worker Flask deployment."""
import json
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


def _discovery(result):
    story = result.get("structured_output") or {}
    return bool(result.get("direct_message") or result.get("direct_messages")
                or story.get("next_scene") or story.get("triggered_files"))


def _begin_reading(directory, info, text, **options):
    # The reply is already durable. A missing map or a malformed old checkpoint
    # must never turn it into a failed request and prompt a duplicate generation.
    from trpg_server.room_ops import joint_turns
    try:
        joint_turns.begin_reading(directory, info, session.get("user_id"), text, **options)
    except Exception:
        current_app.logger.exception("Could not start multiplayer reading time")


def pending_narration(info, request_id, content):
    """Rebuild a deferred server reply without trusting browser text or attribution.

    Called under room_lock. saved_narration consumes the same entry after append.
    """
    from trpg_server.room_kp import kp_control_of
    if (not isinstance(request_id, str) or kp_control_of(info) != "ai"
            or info.get("archived") or info.get("ai_kp_enabled") is False):
        return None
    key = (session.get("user_id"), session.get(SESSION_TOKEN_KEY), str(info["id"]), request_id)
    with _lock:
        entry = current_app.extensions.get("veil_turns", {}).get(key)
        if not entry or not entry[5] or time.monotonic() - entry[0] > _TTL:
            return None
        epoch, answer, _, role, revision = entry[5]
        if (epoch != info.get("dialogue_epoch") or revision != info.get("kp_revision", 0)
                or content != answer):
            return None
        sources = entry[3]
        result = json.loads(entry[1])
    if sources:
        from trpg_server.room_ops.storage import _read_messages
        directory, _ = find_room(info["id"])
        if not directory or not sources.quotes(_read_messages(directory)):
            return None
    meta = dict(aiRequestId=request_id, roleId=role, server_narration=True)
    for dst, src in (("tokenCount", "token_count"), ("promptTokens", "prompt_tokens"),
                     ("completionTokens", "completion_tokens"), ("cachedTokens", "cached_tokens"),
                     ("cacheHitRate", "cache_hit_rate"), ("cacheKey", "cache_key"),
                     ("knowledgeUsage", "knowledge_usage")):
        if src in result:
            meta[dst] = result[src]
    if isinstance(result.get("voice"), dict):
        meta.update(voice=result["voice"], voice_segments=result["voice"].get("segments", []))
    return {"type": "kp", "content": answer, "metadata": meta}


def saved_narration(directory, info, message):
    """Only the matching, once-persisted answer may open a client-posted round."""
    meta = message.get("metadata") or {}
    request_id = meta.get("aiRequestId")
    if not isinstance(request_id, str) or meta.get("private") or meta.get("revealed_to"):
        return
    key = (session.get("user_id"), session.get(SESSION_TOKEN_KEY), str(info["id"]), request_id)
    with _lock:
        turns = current_app.extensions.get("veil_turns", {})
        entry = turns.get(key)
        if not entry or not entry[5] or time.monotonic() - entry[0] > _TTL:
            return
        epoch, answer, options, role, revision = entry[5]
        if epoch != info.get("dialogue_epoch") or answer != message.get("content"):
            return
        turns[key] = (*entry[:5], None)
    if role == "kp":
        _begin_reading(directory, info, answer, **options)


def _public_reply(rid, request_id, data, sources, result, started, epoch):
    """Commit public dice and narration together, even if the POST client went offline.

    Only reader-bound scene handouts can accompany this public turn. Other
    special payloads retain their existing UI paths.
    """
    if (not sources or not sources.answer or not result.get("success") or result.get("error")
            or data.get("prop_id") or data.get("scenario_start") or data.get("world_override")
            or (data.get("role_id") or "kp") != "kp"):
        return None
    handouts = result.get("direct_messages") or []
    if result.get("direct_message") and result["direct_message"] not in handouts:
        return None
    for msg in handouts:
        if not isinstance(msg, dict) or msg.get("type") != "trigger" or not msg.get("content"):
            return None
        meta = msg.get("metadata")
        if not isinstance(meta, dict) or meta.get("scene_handout") is not True:
            return None
        if meta.get("revealed_to") != [session["user_id"]]:
            return error_response("现场资料的收件人已改变", 409)
    tools = result.get("tool_messages") or []
    for tool in tools:
        if not isinstance(tool, dict) or tool.get("type") != "dice" or not tool.get("content"):
            return None
        meta = tool.get("metadata") or {}
        if (not isinstance(meta, dict) or meta.get("check_type") not in ("room", "coc")
                or any(k in meta for k in ("private", "revealed_to", "target_role", "prop_id"))):
            return None

    from trpg_server.media_defaults import normalize_avatar
    from trpg_server.room_clock import room_lock
    from trpg_server.room_mode import ai_kp_enabled
    from trpg_server.room_ops import teams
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
        if info.get("kp_control") == "human_assisted":
            return error_response("真人 KP 正在主持", 409, "human_kp_active")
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
        teams.mark_message(meta, info, find_active_member(info, session.get("user_id")))
        voice = result.get("voice")
        if isinstance(voice, dict):
            meta.update(voice=voice, voice_segments=voice.get("segments", []))
        posted.append(dict(common, id=uuid4().hex, type="kp", sender_name=meta["senderName"],
                           avatar=normalize_avatar(role.get("avatar")), content=sources.answer, metadata=meta))
        for handout in handouts:
            posted.append(dict(handout, **common, id=uuid4().hex))
        # The browser renders posted_messages and would save direct_messages a second time.
        response = jsonify({**result, "posted_messages": posted, "direct_message": None, "direct_messages": []})
        _write_messages(directory, [*messages, *posted])
        _begin_reading(directory, info, sources.answer, discovery=_discovery(result))
    socket = current_app.extensions.get("socketio")
    if socket:
        try:
            for message in posted:
                channel = f"user:{session['user_id']}" if message["type"] == "trigger" else rid
                socket.emit("new_message", {"room_id": rid, "message": message}, room=channel)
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
        if info.get("kp_control") == "human_assisted":
            return error_response("真人 KP 正在主持", 409, "human_kp_active")
        if cached is None:
            return success_response(message="主持人仍在生成回复", status=202)
        _, body, status, _, posted_epoch, _ = cached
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
    pending_reading = None
    try:
        publish = data.get("publish_reply") is True
        # A synchronous generation, replay or draft has no public reading phase.
        # Openings and public turns with attachments are saved by the browser.
        public = publish or data.get("scenario_start") is True or data.get("defer_narration") is True
        initial = (find_room(rid)[1] or {}) if public else {}
        epoch = initial.get("dialogue_epoch")
        response = current_app.make_response(generate())
        result = (response.get_json() or {}) if response.status_code == 200 and response.is_json else {}
        if result and g.kp_sources:
            sources = g.kp_sources
            sources.answer = str(result.get("content") or "").strip()
            if publish:
                committed = _public_reply(rid, request_id, data, sources, result, now, epoch)
                if committed is not None:
                    response = current_app.make_response(committed)
                    if response.status_code == 200:
                        posted_epoch = epoch
        # Authorized world overrides reach here only after the turn pipeline's
        # permission check. They use the same one-shot receipt as other public replies.
        if (public and posted_epoch is _UNPUBLISHED and response.status_code == 200 and result.get("success")
                and result.get("content") and not result.get("error") and not data.get("prop_id")):
            options = dict(opening=data.get("scenario_start") is True, discovery=_discovery(result))
            pending_reading = (epoch, str(result["content"]).strip(), options,
                               str(data.get("role_id") or "kp"), initial.get("kp_revision", 0))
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
            entries[key] = (time.monotonic(), body, status, sources, posted_epoch, pending_reading)
