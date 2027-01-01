import gzip
import json

from test_plugin_ui_host import _app, _login, _clean_plugins


def test_plugin_static_compression_obeys_login_declaration_and_revalidation(tmp_path):
    app, plugins = _app(tmp_path)
    js = plugins/"stage-ui"/"ui"/"stage.js"
    js.write_bytes(b"window.__stage = 1;\n"*256)
    c = app.test_client()
    path = "/api/plugins/stage-ui/assets/ui/stage.js"
    gz = {"Accept-Encoding":"gzip"}
    assert c.get(path,headers=gz).status_code == 401
    _login(c)
    raw = c.get(path)
    encoded = c.get(path,headers=gz)
    assert encoded.status_code == 200 and encoded.headers["Content-Encoding"]=="gzip"
    assert gzip.decompress(encoded.data)==raw.data==js.read_bytes()
    assert "Accept-Encoding" in encoded.vary
    assert encoded.cache_control.private and encoded.cache_control.no_cache
    assert encoded.headers["X-Content-Type-Options"]=="nosniff"
    cond = dict(gz, **{"If-None-Match":encoded.headers["ETag"]})
    assert c.get(path,headers=cond).status_code == 304
    assert c.get(path,headers={"If-None-Match":encoded.headers["ETag"]}).status_code == 200
    assert app.test_client().get(path,headers=cond).status_code==401
    assert c.get(path.replace("stage.js","other.js"),headers=cond).status_code == 404
    partial=c.get(path,headers=dict(gz,Range="bytes=0-4"))
    assert partial.status_code==206 and partial.data==b"windo"
    js.write_bytes(b"window.__stage = 2;\n"*256)
    assert gzip.decompress(c.get(path,headers=cond).data) == js.read_bytes()


def test_startup_general_settings_keep_the_public_projection(tmp_path):
    app,_ = _app(tmp_path)
    c = app.test_client()
    url = "/api/config/general"
    raw = c.get(url)
    enc = c.get(url,headers={"Accept-Encoding":"gzip"})
    assert raw.status_code==enc.status_code==200
    assert enc.cache_control.no_store and enc.headers["Content-Encoding"]=="gzip"
    assert json.loads(gzip.decompress(enc.data)) == raw.get_json()
    assert c.get("/api/plugins/ui",headers={"Accept-Encoding":"gzip"}).status_code == 401
