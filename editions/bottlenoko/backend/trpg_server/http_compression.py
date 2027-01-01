"""首屏文本资源、角色目录与剧本读取的 gzip 协商。只缓存固定目录内的静态文件。"""
from functools import lru_cache
from gzip import compress
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from stat import S_ISREG

from flask import current_app, request, send_file, send_from_directory
from werkzeug.http import generate_etag
from werkzeug.security import safe_join

_MIN_BYTES = 1024


def _accepts_gzip():
    encodings = request.accept_encodings
    return (
        current_app.config.get("HTTP_GZIP_ENABLED", True)
        and "Range" not in request.headers
        and encodings["gzip"] > 0
        and encodings["gzip"] >= encodings["identity"]
    )


@lru_cache(maxsize=16)
def _static_gzip(raw: bytes):
    # 同名文件部署时可能保留时间戳和长度，按实际内容复用压缩结果。
    data = compress(raw, compresslevel=5, mtime=0)
    return data, generate_etag(data)


def frontend_file(directory: Path, filename: str, *, versioned=False):
    """保持条件请求与 Range 语义。压缩版有独立的 ETag，未命中则走 Flask 原始路径。"""
    if not filename.endswith((".html", ".js", ".css", ".json")):
        return send_from_directory(directory, filename)

    # 只对指定的公共依赖启用版本化。校验实际字节，不能凭查询参数长期缓存。
    version = request.args.get("v") if versioned and "Range" not in request.headers else None
    gzip = _accepts_gzip()
    if (gzip or version) and (joined := safe_join(str(directory), filename)):
        path = Path(joined)
        try:
            stat = path.stat()
            if S_ISREG(stat.st_mode) and _MIN_BYTES <= stat.st_size <= 2 * 1024 * 1024:
                raw = path.read_bytes()
                verified = version and version == sha256(raw).hexdigest()[:16]
                body, etag = _static_gzip(raw) if gzip else (raw, None)
                encoded = len(body) < len(raw)
                if verified or encoded:
                    response = send_file(
                        BytesIO(body if encoded else raw), download_name=path.name,
                        last_modified=stat.st_mtime, etag=etag if encoded else generate_etag(raw),
                    )
                    if encoded:
                        response.headers["Content-Encoding"] = "gzip"
                    if verified:
                        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
                    response.vary.add("Accept-Encoding")
                    return response
        except OSError:
            # 部署切换期间文件可能被替换，交给正常的静态资源处理流程。
            pass

    response = send_from_directory(directory, filename)
    response.vary.add("Accept-Encoding")
    return response


def scenario_response(response):
    """剧本 JSON 仅协商传输编码，不共享任何用户响应。"""
    response.headers["Cache-Control"] = "private, no-store"
    return gzip_json(response)


def gzip_json(response):
    """仅协商 JSON 的传输编码，保留调用方的缓存策略。"""
    response.vary.add("Accept-Encoding")
    if (
        response.status_code == 200 and response.is_json and not response.is_streamed
        and "Content-Encoding" not in response.headers
        and (response.content_length or 0) >= _MIN_BYTES and _accepts_gzip()
    ):
        raw = response.get_data()
        body = compress(raw, compresslevel=3, mtime=0)
        if len(body) < len(raw):
            response.set_data(body)
            response.headers["Content-Encoding"] = "gzip"
    return response
