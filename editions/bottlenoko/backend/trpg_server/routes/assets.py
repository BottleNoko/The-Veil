import json
from pathlib import Path
import re
from uuid import uuid4
from urllib.parse import unquote, urlsplit

from flask import Blueprint, Response, current_app, request, send_from_directory, session

from trpg_server.ai_platform_config import load_public_platform_config
from trpg_server.http_compression import frontend_file
from trpg_server.responses import error_response, success_response
from trpg_server.security import is_allowed_upload, normalize_filename, safe_join

from trpg_server.settings import (
    AI_PLATFORM_ASSETS_DIR,
    AI_PLATFORM_SECRET_DIR,
    AVATARS_DIR,
    CHARACTERS_DIR,
    CONFIG_DIR,
    RUNTIME_DIR,
    SCENARIO_COVERS_DIR,
    SCENARIOS_DIR,
    THEME_ASSETS_DIR,
    TOOLS_DIR,
    VENDOR_ASSETS_DIR,
)

bp = Blueprint("assets", __name__)

# 不再允许静态直出的设置文件（含站点/网络/穿透设置，避免密钥与内网信息外泄）。
_BLOCKED_CONFIG_FILES = frozenset({"general.toml", "site.json", "network.json", "penetration.json"})

# `/data/characters` 只对外提供角色头像；角色卡 JSON（investigator-*.json 与
# `<id>/character.json`）含完整属性/背景/随身物品，不能匿名直出。
_CHARACTER_DATA_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp", "bmp"}

# 主页聊天附件上传目录与限制（图片/视频/常用文档）。
CHAT_UPLOAD_DIR = RUNTIME_DIR / "uploads" / "chat"
CHAT_UPLOAD_MAX_BYTES = 20 * 1024 * 1024
_CHAT_UPLOAD_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp", "bmp"}
# 图片魔数：防止把任意内容改个扩展名就伪装成图片上传（后续还会作为静态资源对外提供）。
_IMAGE_SIGNATURES = {
    "png": (b"\x89PNG\r\n\x1a\n",),
    "jpg": (b"\xff\xd8\xff",),
    "jpeg": (b"\xff\xd8\xff",),
    "gif": (b"GIF87a", b"GIF89a"),
    "bmp": (b"BM",),
}
CHAT_UPLOAD_EXTENSIONS = {
    "png", "jpg", "jpeg", "gif", "webp", "bmp",
    "mp4", "webm", "ogg", "mov", "m4v",
    "pdf", "txt", "md", "markdown", "json", "csv", "zip", "rar", "7z",
    "doc", "docx", "xls", "xlsx", "ppt", "pptx", "rtf",
}


def _image_content_matches(raw: bytes, suffix: str) -> bool:
    suffix = suffix.lower()
    if suffix == "webp":
        return raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"
    signatures = _IMAGE_SIGNATURES.get(suffix)
    return bool(signatures) and any(raw.startswith(signature) for signature in signatures)


def _chat_upload_dir() -> Path:
    return Path(current_app.config.get("CHAT_UPLOAD_DIR", CHAT_UPLOAD_DIR))


def _get_config_dir():
    return current_app.config.get("CONFIG_DIR", CONFIG_DIR)


def _get_ai_platform_secret_dir():
    return current_app.config.get("AI_PLATFORM_SECRET_DIR", AI_PLATFORM_SECRET_DIR)


def _with_no_cache(response):
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


@bp.route("/assets/avatars/<path:filename>")
def serve_avatar(filename):
    return _with_no_cache(send_from_directory(AVATARS_DIR, filename))


@bp.route("/assets/scenario_covers/<path:filename>")
def serve_scenario_cover(filename):
    if not session.get("user_id"):
        return error_response("Please login first", 401)
    return _with_no_cache(send_from_directory(SCENARIO_COVERS_DIR, filename))


@bp.route("/assets/scenarios/<path:filename>")
def serve_scenario_asset(filename):
    from trpg_server.json_store import read_json
    from trpg_server.routes.scenarios import can_read_scenario_body

    # 私密资料缺少授权时，游客和无权限成员得到相同的空响应，含 HEAD 与 Range。
    denied = _with_no_cache(Response(status=404))
    denied.vary.add("Cookie")
    if not session.get("user_id"):
        if "trigger-content" in filename.casefold().split("/"):
            return denied
        return error_response("Please login first", 401)
    # A map fetch may race a session switch in another tab. Reject before any 304.
    if "X-Atlas-User" in request.headers and request.headers["X-Atlas-User"] != str(session["user_id"]):
        return _with_no_cache(Response(status=403))
    root = Path(current_app.config.get("SCENARIOS_DIR", SCENARIOS_DIR)).resolve()
    from trpg_server.agents.kp_handout_access import can_read
    try:
        relative = safe_join(root, filename).relative_to(root)
    except (ValueError, OSError, RuntimeError):
        return denied
    if relative.as_posix() != filename or "\\" in filename:
        return denied
    if "trigger-content" in (part.casefold() for part in relative.parts):
        if not can_read(root, relative):
            return denied
        response = _with_no_cache(send_from_directory(root, filename))
        response.headers["Cache-Control"] = "private, no-store"
        response.vary.add("Cookie")
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response
    name = _normalize_static_path(filename)
    if not name or "/" not in name or (root / name).resolve() != root / name:
        return error_response("Not found", 404)
    descriptor = root / name.split("/", 1)[0] / "scenario.json"
    row = read_json(descriptor, default={})
    if not isinstance(row, dict) or not row:
        return error_response("Not found", 404)
    if not can_read_scenario_body(row):
        path = "/assets/scenarios/" + name
        is_image = is_allowed_upload(name, _CHARACTER_DATA_IMAGE_EXTENSIONS)
        is_cover = is_image and _scenario_media_path(row.get("cover")) == path
        if not is_cover and not _released_scenario_asset(row, path):
            return error_response("Permission denied", 403)
    response = send_from_directory(root, name)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def _scenario_media_path(value):
    try:
        return unquote(urlsplit(str(value or "")).path)
    except ValueError:
        return ""


def _released_scenario_asset(row, path):
    """Only a trigger actually issued to this viewer grants access to its attachment."""
    from trpg_server.json_store import read_json
    from trpg_server.room_access import find_active_member, rooms_dir
    from trpg_server.room_ops.visibility import visible_messages

    if not row.get("id") or not is_allowed_upload(path, CHAT_UPLOAD_EXTENSIONS - {"json"}):
        return False
    for file in Path(rooms_dir()).glob("*/info.json"):
        info = read_json(file, default={})
        if not isinstance(info, dict) or str(info.get("scenario_id")) != str(row["id"]):
            continue
        if not find_active_member(info, session["user_id"]):
            continue
        for msg in visible_messages(file.parent, info):
            if msg.get("type") != "trigger" or msg.get("sender_id"):
                continue
            metadata = msg.get("metadata") or {}
            if not isinstance(metadata, dict) or not metadata.get("trigger_id"):
                continue
            if _scenario_media_path(metadata.get("asset_url")) == path:
                return True
            if metadata.get("content_mode") == "attachment":
                urls = re.findall(r"\]\(([^)]+)\)", str(msg.get("content") or ""))
                if any(_scenario_media_path(url) == path for url in urls):
                    return True
    return False


@bp.route("/assets/aiplatform/<path:filename>")
def serve_aiplatform_icon(filename):
    return _with_no_cache(send_from_directory(AI_PLATFORM_ASSETS_DIR, filename))


@bp.route("/assets/vendor/<path:filename>")
def serve_vendor_asset(filename):
    return frontend_file(VENDOR_ASSETS_DIR, filename, versioned=filename.endswith((".css", ".js")))


@bp.route("/assets/theme/<path:filename>")
def serve_theme_asset(filename):
    return send_from_directory(THEME_ASSETS_DIR, filename)


def _normalize_static_path(filename):
    """把静态文件名规范化为相对 POSIX 路径。

    拒绝绝对路径、隐藏文件与 ``.``/``..`` 段，避免 ``send_from_directory``
    在解析路径时绕过按文件名做的黑名单（例如 ``./general.toml``）。
    """

    raw = str(filename or "").replace("\\", "/").strip()
    if not raw or raw.startswith(("/", ".")):
        return None
    parts = [part for part in raw.split("/") if part not in ("", ".")]
    if not parts or any(part == ".." for part in parts):
        return None
    return "/".join(parts)


@bp.route("/config/<path:filename>")
def serve_config(filename):
    # 人类设置文件改经 /api/config/general（JSON，密钥掩码）读取；直接静态暴露
    # general.toml 会把穿透令牌等密钥回传给未登录访客。aiplatform JSON 仍走此处
    # （load_public_platform_config 会剔除 api_key）。
    filename = _normalize_static_path(filename)
    if filename is None or filename.rsplit("/", 1)[-1].lower() in _BLOCKED_CONFIG_FILES:
        return error_response("Not found", 404, "Not found")
    if filename.startswith("aiplatform/") and filename.endswith(".json"):
        config_path = safe_join(_get_config_dir(), filename)
        if config_path.exists():
            secret_path = safe_join(_get_ai_platform_secret_dir(), filename.split("/", 1)[1])
            config = load_public_platform_config(config_path, secret_path)
            response = Response(json.dumps(config, ensure_ascii=False, indent=2) + "\n", mimetype="application/json")
            return _with_no_cache(response)
    return send_from_directory(_get_config_dir(), filename)


@bp.route("/data/characters/<path:filename>")
def serve_character_data(filename):
    # 仅头像图片可匿名访问；角色卡 JSON 需要登录后走 API（归属校验在 characters 路由）。
    if not is_allowed_upload(filename, _CHARACTER_DATA_IMAGE_EXTENSIONS):
        return error_response("Not found", 404, "Not found")
    characters_dir = current_app.config.get("CHARACTERS_DIR", CHARACTERS_DIR)
    return _with_no_cache(send_from_directory(characters_dir, filename))


@bp.route("/data/tools/<path:filename>")
def serve_tool_script(filename):
    return _with_no_cache(send_from_directory(TOOLS_DIR, filename))


@bp.route("/api/assets/upload", methods=["POST"])
def upload_chat_asset():
    """接收主页聊天附件，保存到 uploads 目录并返回可访问 URL。"""
    if "user_id" not in session:
        return error_response("Please login first", 401, "Not logged in")
    uploaded = request.files.get("file")
    if not uploaded or not uploaded.filename:
        return error_response("Please provide a file", 400, "No file")
    if not is_allowed_upload(uploaded.filename, CHAT_UPLOAD_EXTENSIONS):
        return error_response("Unsupported file type", 400, "Invalid file type")
    raw = uploaded.read(CHAT_UPLOAD_MAX_BYTES + 1)
    if len(raw) > CHAT_UPLOAD_MAX_BYTES:
        return error_response("File is too large", 413, "File too large")
    suffix = Path(uploaded.filename).suffix.lstrip(".").lower()
    if suffix in _CHAT_UPLOAD_IMAGE_EXTENSIONS and not _image_content_matches(raw, suffix):
        return error_response("Invalid image file", 400, "Invalid file content")

    upload_dir = _chat_upload_dir()
    upload_dir.mkdir(parents=True, exist_ok=True)
    display_name = normalize_filename(uploaded.filename, "attachment")
    stored_name = f"{uuid4().hex}_{display_name}"
    (upload_dir / stored_name).write_bytes(raw)
    return success_response(
        {
            "url": f"/assets/uploads/{stored_name}",
            "name": display_name,
            "size": len(raw),
            "content_type": uploaded.mimetype or "",
        },
        "File uploaded successfully",
        201,
    )


@bp.route("/assets/uploads/<path:filename>")
def serve_chat_upload(filename):
    return _with_no_cache(send_from_directory(_chat_upload_dir(), filename))
