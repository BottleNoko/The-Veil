"""道具查看器与团录共用中文字体，权限先于字体与渲染检查。"""
import json
from pathlib import Path

import pymupdf
import pytest

from test_props import _api_app, _api_room, _create, _headers, _login
from trpg_server.room_log import fonts


@pytest.mark.parametrize("system_path", [
    r"C:\Windows\Fonts\msyh.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
])
def test_platform_candidates(monkeypatch, tmp_path, system_path):
    monkeypatch.setattr(fonts.os.path, "exists", lambda p: p == system_path)
    monkeypatch.setattr(fonts, "_is_usable_font", lambda p: str(p) == str(Path(system_path)))
    assert fonts.resolve_font(data_dir=tmp_path)[1] == str(Path(system_path).resolve())


def test_override_and_attachment_outputs(monkeypatch, tmp_path):
    # 通过内置中文字体构造临时文件，不依赖测试宿主的字体安装。
    configured = tmp_path / "Room Font.ttf"
    configured.write_bytes(pymupdf.Font("cjk").buffer)
    assert 'url("Room Font.ttf")' in fonts.font_css(configured)
    monkeypatch.setattr(fonts, "CANDIDATES", ())
    room = _api_room(tmp_path)
    app = _api_app(tmp_path, f'[room_log]\nfont_file = {json.dumps(str(configured))}\n')
    app.config["DATA_DIR"] = tmp_path / "empty"
    owner, player = app.test_client(), app.test_client()
    _login(owner)
    _login(player, user_id=2, username="player2")
    prop = _create(owner, room)
    url = f"/api/rooms/{room}/props/{prop['id']}"
    for fmt in ("png", "pdf"):
        assert player.get(f"{url}/render?format={fmt}").status_code == 404
    assert owner.post(f"{url}/reveal", json={"to": [2]}, headers=_headers()).status_code == 200
    png = player.get(f"{url}/render?format=png")
    assert png.status_code == 200 and png.mimetype == "image/png"
    pix = pymupdf.Pixmap(png.data)
    assert pix.width > 100 and pix.height > 100 and not pix.is_unicolor
    pdf = player.get(f"{url}/render?format=pdf")
    assert pdf.status_code == 200 and pdf.mimetype == "application/pdf"
    with pymupdf.open(stream=pdf.data, filetype="pdf") as doc:
        text = "".join(page.get_text() for page in doc)
        assert "何清越" in text and "书房" in text and "\ufffd" not in text


def test_bad_configured_font_does_not_fall_back(tmp_path):
    room = _api_room(tmp_path)
    app = _api_app(tmp_path, '[room_log]\nfont_file = "no-such-font-veil.ttf"\n')
    owner = app.test_client()
    _login(owner)
    prop = _create(owner, room)
    response = owner.get(f"/api/rooms/{room}/props/{prop['id']}/render?format=png")
    assert response.status_code == 503
    assert response.get_json()["error"] == "prop.font_missing"
