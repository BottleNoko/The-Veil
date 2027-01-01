"""使用本机构建和测试账号，验证插画优先级、权限切换与缓存。"""
from pathlib import Path

from flask import Flask
from tests.test_room_list_ui import browser, page, PUBLIC  # noqa: F401


def test_only_fingerprinted_public_art_is_immutable(monkeypatch, tmp_path):
    from trpg_server.routes import pages
    monkeypatch.setattr(pages, "FRONTEND_DIST_DIR", tmp_path)
    app = Flask(__name__)
    app.register_blueprint(pages.bp)
    c = app.test_client()
    for name in ["art/icon.aabbccddeeff0123.webp", "art/icon.webp", "other/icon.aabbccddeeff0123.webp"]:
        file = tmp_path / name
        file.parent.mkdir(exist_ok=True)
        file.write_bytes(b"art")
        result = c.get("/" + name)
        assert result.status_code == 200
        if name.startswith("art/icon.aa"):
            assert result.cache_control.immutable and result.cache_control.max_age == 31536000
        else:
            assert result.cache_control.no_cache and not result.cache_control.immutable


def test_artwork_precedence_and_failure(page):
    paths = page.evaluate("""() => {
      const avatar = TrpgAvatar, cover = '/assets/scenario_covers/my-art.png';
      const titles = ['旧村','钟楼','海底','雪夜'];
      if (safeScenarioCover('海底',cover,true) !== cover) throw Error("upload lost");
      if (!safeScenarioCover('海底').startsWith("data:image/svg")) throw Error("editor fallback");
      if (roomCoverHtml({cover}).indexOf(cover) < 0) throw Error("room upload lost");
      return titles.map(title=>safeScenarioCover(title, '', true));
    }""")
    assert len(set(paths)) == 4
    for path in paths:
        assert path.startswith("/art/") and (PUBLIC / path[1:]).is_file()
    page.wait_for_selector("#scenarioList .scenario-card > img", state="attached")
    assert page.evaluate("""() => {
      const img=document.querySelector('#scenarioList .scenario-card > img');
      img.src='/assets/scenario_covers/gone.png';
      img.dispatchEvent(new Event('error'));
      if(!img.getAttribute('src').startsWith('/art/'))return false;
      img.dispatchEvent(new Event('error'));
      return img.src.startsWith('data:image/svg');
    }""")


def test_lobby_online_count_and_account_change(page):
    page.evaluate("""() => {
      window.switchMainTab('home');
      requests.live[0].finish('live');
      requests.old[0].finish();
    }""")
    page.wait_for_selector('#v2Lobby .v2party [data-room-online-count="live"]')
    page.evaluate("TrpgSocket.receive('room_presence_changed',{room_id:'live',online_count:2,member_count:4})")
    assert "2/4" in page.locator("#v2Lobby .v2party").inner_text()
    page.evaluate("""() => {
      window.currentUser = null;
      window.dispatchEvent(new CustomEvent('trpg:user-changed',{detail:null}));
    }""")
    assert not page.locator("#v2Lobby [data-room-online-count]").count()
    assert page.locator("#v2Lobby").is_hidden()
    assert not page.locator("#v2Lobby h2").text_content()


def test_lobby_art_only_after_restore(page):
    assert page.evaluate("""() => {
      const root=document.documentElement;
      const art=()=>getComputedStyle(document.querySelector('.v2picture')).backgroundImage;
      root.setAttribute('data-veil-restore','');
      const hidden=art()==='none';
      root.removeAttribute('data-veil-restore');
      return hidden && art().includes('/art/');
    }""")
