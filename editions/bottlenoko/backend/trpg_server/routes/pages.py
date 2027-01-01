import re

from flask import Blueprint, abort

from trpg_server.http_compression import frontend_file
from trpg_server.settings import FRONTEND_DIST_DIR

bp = Blueprint("pages", __name__)


def _no_cache(response):
    """页面与本地资源必须每次回源校验。

    这些文件名固定（如 ``js/react/main.css``）且不含内容指纹，若交给浏览器按
    Last-Modified 做启发式长期缓存，前端更新后手机等设备会持续加载旧样式，表现为
    「改了 CSS 但界面上看不到变化」。强制 ``no-cache``：浏览器仍可用 304 复用缓存，
    但每次都会先问一次服务器，保证拿到的是最新文件。
    """
    response.headers["Cache-Control"] = "no-cache, must-revalidate"
    return response


@bp.route("/")
def serve_index():
    return _no_cache(frontend_file(FRONTEND_DIST_DIR, "index.html"))


@bp.route("/<path:path>")
def serve_static(path):
    if path == "data" or path.startswith("data/"):
        abort(404)
    # Never fall back to serving application files outside the public build.
    if not (FRONTEND_DIST_DIR / path).resolve().is_relative_to(FRONTEND_DIST_DIR.resolve()):
        abort(404)
    locale = path in ("locales/zh_cn.json", "locales/en_us.json")
    response = frontend_file(FRONTEND_DIST_DIR, path, versioned=locale)
    if locale and response.cache_control.immutable:
        return response
    # 只有构建生成的内容指纹入口允许跳过重复校验。
    if re.fullmatch(r"(?:js/boot/[a-z0-9_-]+\.[a-f0-9]{16}\.(?:js|css)|art/[a-z]+\.[a-f0-9]{16}\.webp)", path):
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response
    return _no_cache(response)
