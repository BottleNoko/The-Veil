"""Keeper controls for the existing room-wide immersive and narration pipelines."""
from contextlib import contextmanager
import re

from flask import current_app, request, session

from trpg_server import keeper_extensions as ext, room_clock, room_kp
from trpg_server.agents.room_state import load_room_state
from trpg_server.house_rules_store import flat_rules
from trpg_server.immersive import config, external_music, illustration, scenario_cache, service
from trpg_server.immersive.analyzer import analyze_narrative
from trpg_server.room_ops.storage import _get_config_dir, _get_scenarios_dir, _read_messages, _read_room, _write_messages
from trpg_server.voice import config as voice_config, director

ACTIONS = ("ambience_music", "ambience_illustration", "voice_message")
_MOODS = {"日常": "daily", "平静": "daily", "悬疑": "suspense", "不安": "unease", "恐怖": "horror",
          "紧张": "urgency", "紧迫": "urgency", "悲伤": "sorrow", "庄严": "awe", "余波": "aftermath"}
# Only a named soundscape, never private notes or a raw custom prompt, enters a public cue.
_SOUNDS = (("雷雨", r"雷|暴雨|风暴|storm|thunder"), ("雨声", r"雨|rain"), ("火焰", r"火|flame|fire"),
           ("森林", r"森林|树林|丛林|forest|woods"), ("风声", r"风|山|海|wind|coast"),
           ("街道", r"街|城市|车|street|city"), ("室内", r"室内|房间|旅店|办公室|indoor|room"))


def authorize(info, uid, *, direct=False):
    if room_kp.is_human_kp_mode(info) or not direct:
        if request.headers.get("X-Book-User") != str(uid):
            raise ext.Refusal("账号已变化，请刷新房间", 403, "account_changed")
        ext.require_ai(info, uid)
    else:
        from trpg_server.room_ops.access import _can_manage
        if not _can_manage(info):
            raise ext.Refusal("无房间控制权限", 403, "permission_denied")
        if info.get("archived"):
            raise ext.Refusal("房间已归档", 409, "room_archived")
        if not room_kp.ai_available(info):
            raise ext.Refusal("本房间已关闭 AI", 409, "ai_disabled")


def _settings(info):
    rules = flat_rules(info)
    settings = config.load_immersive_settings(_get_config_dir())
    switches = config.resolve_room_switches(settings, rules)
    blocks = config.resolve_audio_blocks(settings, rules,
                                         music_model_available=config.music_model_available(_get_config_dir()))
    voice = voice_config.resolve_room_voice(voice_config.load_voice_settings(_get_config_dir()), rules)
    enabled = room_kp.ai_available(info) and not info.get("archived")
    caps = dict(music=enabled and switches["music"] and blocks["music"] in ("procedural", "external")
                and config.resolve_music_source(settings, rules) != "bgm",
                ambient=enabled and switches["music"] and blocks["ambient"],
                illustration=enabled and switches["illustration"],
                voice=enabled and bool(settings.get("enabled")) and voice["enabled"] and voice["engine_available"])
    return settings, caps, blocks, voice


def _narration(row):
    if not room_kp.public_dialogue(row) or row["type"] != "kp" or not row.get("id"):
        return False
    meta = row.get("metadata") or {}
    return bool(isinstance(row.get("content"), str) and row["content"].strip()
                and not any(obj.get(k) for obj in (row, meta)
                            for k in ("bag_request", "ooc", "server_narration", "aiRequestId", "dice_roll"))
                and meta.get("kp_speak_mode", "narrator") in ("narrator", "npc"))


def _scene(directory, info, state, runtime=None):
    _, _, location, scene = ext.world(directory, info, state, runtime)
    if scene.get("visibility") == "kp_only":
        scene = {}
    title = str(scene.get("title") or scene.get("name") or "当前场景")[:48]
    text = scene.get("summary") or scene.get("body") or scene.get("content") or scene.get("description") or ""
    return location, title, str(text)[:800]


def _profile(text, settings):
    lowered = text.lower()
    hint = next((key for key in config.PROFILES if key == lowered), None)
    hint = hint or next((v for k, v in _MOODS.items() if k in text), None)
    analysis = analyze_narrative(text, default_profile=hint or settings.get("music_default_profile", "daily"),
                                 default_intensity=settings.get("music_default_intensity", "medium"))
    sound = next((label for label, pattern in _SOUNDS if re.search(pattern, text, flags=re.I)), "")
    return hint or analysis["profile"], analysis["intensity"], sound


def snapshot(directory, info, state, runtime):
    settings, caps, _, _ = _settings(info)
    _, title, text = _scene(directory, info, state, runtime)
    profile, _, sound = _profile(title + " " + text, settings)
    latest = next((m for m in reversed(_read_messages(directory))
                   if _narration(m) and (m.get("metadata") or {}).get("kp_speak_mode") != "npc"), None)
    return dict(**caps, scene=title, profile=profile, sound=sound,
                message_id=latest["id"] if latest else None,
                voiced=bool(latest and (latest.get("metadata") or {}).get("voice")))


def _check(info, uid, feature, direct):
    authorize(info, uid, direct=direct)
    settings, caps, blocks, voice = _settings(info)
    if not caps[feature]:
        label = {"music": "实时配乐", "ambient": "环境音", "illustration": "场景配图", "voice": "旁白配音"}[feature]
        raise ext.Refusal(f"{label}未开启或引擎不可用，请检查站点与房间设置", 403, feature+"_disabled")
    return settings, blocks, voice


def _message(rows, key):
    message = next((m for m in rows if m.get("id") == key), None)
    if not message or not _narration(message):
        raise ext.Refusal("请选择本房间公开的真人 KP 发言", 404, "narration_missing")
    return message


def _voice(directory, info, data, guard):
    key = ext.text(data.get("message_id"), 128)
    with guard():
        message = _message(_read_messages(directory), key)
        if (message.get("metadata") or {}).get("voice"):
            return dict(message_id=key, reused=True)
    result = director.prepare_voice(message["content"], room_id=str(info["id"]), room_dir=directory,
                                    house_rules=flat_rules(info), message_id=key,
                                    config_dir=_get_config_dir(), defer_quota=True)
    payload = result.get("voice")
    if not payload or not payload.get("playable") or not payload.get("segments"):
        raise ext.Refusal("语音引擎不可用或没有可朗读的内容", 503, "voice_unavailable")
    with guard() as live:
        rows = _read_messages(directory)
        current = _message(rows, key)
        if current["content"] != message["content"]:
            raise ext.Refusal("旁白内容已修改，请重新选择", 409, "narration_stale")
        if (current.get("metadata") or {}).get("voice"):
            return dict(message_id=key, reused=True)
        config_now = _settings(live)[3]
        room_voice = voice_config.load_room_voice(directory)
        allowed, _ = voice_config.consume_room_quota(room_voice, config_now["room_hourly_cap"])
        if not allowed:
            raise ext.Refusal("本房间本小时配音额度已用完", 409, "voice_quota")
        if not voice_config.save_room_voice(directory, room_voice):
            raise ext.Refusal("配音记录保存失败，请重试", 503, "voice_unavailable")
        current["metadata"] = dict(current.get("metadata") or {}, voice=payload, voice_segments=payload["segments"])
        _write_messages(directory, rows)
        socket = current_app.extensions.get("socketio")
        if socket:
            socket.emit("room_messages_changed", dict(room_id=str(info["id"]), message_id=key), room=str(info["id"]))
        ext.announce(live)
    return dict(message_id=key, reused=False)


def execute(directory, data, *, direct=False):
    """Check both before work and immediately before any room-visible commit."""
    uid = session["user_id"]
    action = data.get("action")
    feature = {"ambience_music": "music", "ambience_illustration": "illustration", "voice_message": "voice"}[action]
    if feature == "music" and data.get("mode") == "ambient":
        feature = "ambient"
    with room_clock.room_lock(directory):
        info = _read_room(directory)
        settings, blocks, voice = _check(info, uid, feature, direct)
        version = ext.version(info)
        scene = None if feature == "voice" else _scene(directory, info, load_room_state(directory))

    @contextmanager
    def guard():
        with room_clock.room_lock(directory):
            fresh = _read_room(directory)
            _, current_blocks, current_voice = _check(fresh, uid, feature, direct)
            if (ext.version(fresh) != version or fresh.get("kp_control") != info.get("kp_control")
                    or (feature == "music" and blocks["music"] != current_blocks["music"])
                    or (feature == "voice" and voice != current_voice)
                    or (scene and scene != _scene(directory, fresh, load_room_state(directory)))):
                raise ext.Refusal("场景、主持或配置已改变，未发布旧结果", 409, "ambience_stale")
            yield fresh

    if feature == "voice":
        return _voice(directory, info, data, guard)
    _, title, text = scene
    hint = data.get("prompt") or data.get("mood") or (data.get("scene") if direct else "") or ""
    hint = ext.text(hint, 800) if hint else ""
    profile, intensity, sound = _profile(hint or (title + " " + text), settings)
    profile = data.get("profile") or profile
    intensity = data.get("intensity") or intensity
    if (not isinstance(profile, str) or not isinstance(intensity, str)
            or profile not in config.PROFILES or intensity not in config.INTENSITIES):
        raise ext.Refusal("请检查氛围和强度")
    if direct and data.get("scene"):
        title = ext.text(data["scene"], 800)[:120]
    cue = dict(room_id=str(info["id"]), room_dir=directory, profile=profile, intensity=intensity)
    scenario_id = str(info.get("scenario_id") or "")
    if feature == "illustration":
        detail = hint or text or title
        return service.generate_illustration_now(
            **cue, settings=settings, scene=title, prompt_override=illustration.build_prompt_for_scene(detail, profile, intensity),
            fingerprint=scenario_cache.scene_fingerprint(hint or title, profile, intensity),
            scenario_id=scenario_id, scenarios_dir=_get_scenarios_dir(), config_dir=_get_config_dir(),
            house_rules=flat_rules(info), force=direct, turn_index=data.get("turn") if type(data.get("turn")) is int else 0,
            commit_guard=guard)
    if data.get("mode", "music") not in ("music", "ambient"):
        raise ext.Refusal("请选择配乐或环境音")
    cue["scene"] = (sound or title)[:48]
    if feature == "music" and blocks["music"] == "external":
        result = external_music.search_and_select(**cue, scenario_id=scenario_id, settings=settings,
                                                  house_rules=flat_rules(info), trigger="manual",
                                                  config_dir=_get_config_dir(), scenarios_dir=_get_scenarios_dir())
        if result.get("status") != "selected":
            raise ext.Refusal("当前没有可用的外链曲目", 409, "external_music_unavailable")
        with guard():
            return external_music.publish_selection(result, room_dir=directory, room_id=cue["room_id"], settings=settings)
    with guard():
        if feature == "ambient":
            return service.set_ambient_directive(**cue)
        return service.set_music_directive(**cue, settings=settings, scenario_id=scenario_id)
