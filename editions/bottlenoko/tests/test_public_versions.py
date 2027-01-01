"""版本校验只影响公共依赖，不能拿任意查询参数长期缓存固定文件。"""
import gzip
from hashlib import sha256

import pytest

from test_frontend_gzip import GZIP, browser
from trpg_server.routes import assets, pages


@pytest.mark.parametrize("url", ["/locales/zh_cn.json", "/assets/vendor/app.js"])
@pytest.mark.parametrize("headers", [{}, GZIP])
def test_only_exact_versions_of_public_assets_are_immutable(browser, url, headers):
    body = b"body" * 2000
    v = sha256(body).hexdigest()[:16]
    path = url + "?v=" + v
    res = browser.get(path, headers=headers)
    assert res.status_code == 200 and res.cache_control.immutable
    assert res.cache_control.public and res.cache_control.max_age == 31536000
    assert (gzip.decompress(res.data) if headers else res.data) == body
    cond = browser.get(path, headers={**headers, "If-None-Match": res.headers["ETag"]})
    assert cond.status_code == 304
    for candidate in (url, url + "?v=0000000000000000", "/?v=" + v,
                      "/index.html?v=" + v, "/js/boot/main.css?v=" + v):
        assert not browser.get(candidate, headers=headers).cache_control.immutable
    part = browser.get(path, headers={**headers, "Range": "bytes=0-3"})
    assert part.status_code == 206 and part.data == b"body" and not part.cache_control.immutable
    file = (pages.FRONTEND_DIST_DIR / "locales/zh_cn.json" if "locales" in url
            else assets.VENDOR_ASSETS_DIR / "app.js")
    file.write_bytes(b"news" * 2000)
    latest = browser.get(path, headers=headers)
    assert not latest.cache_control.immutable
    assert (gzip.decompress(latest.data) if headers else latest.data) == b"news" * 2000
