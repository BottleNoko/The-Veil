"""Native HomeChat, chat.js and book.js. Only room data, HTTP and sockets are simulated."""
import html
import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

from test_human_kp_p1 import game
from test_human_kp_p2 import table
from test_human_kp_p4 import ROOT, copy_books, _browser
from test_human_kp_p5 import story


def build_sample(folder, snapshot):
    public = ROOT / "dist/public"
    vendor = ROOT / "data/assets/vendor"
    copy_books(folder)
    for asset in ("motion-dice.js", "motion-dice.css"):
        shutil.copyfile(ROOT / "data/plugins/motion-dice/ui" / asset, folder / asset)
    shutil.copyfile(public / "js/react/main.js", folder / "home.js")
    shutil.copyfile(public / "js/latex.js", folder / "latex.js")
    shutil.copyfile(public / "js/chat.js", folder / "chat.js")
    shutil.copyfile(next((public / "js/boot").glob("main.*.css")), folder / "main.css")
    shutil.copyfile(vendor / "bootstrap/bootstrap.min.css", folder / "bootstrap.css")
    shutil.copytree(vendor / "font-awesome", folder / "icons")
    shutil.copyfile(ROOT / "tests/tools/human_kp_ink_ui.html", folder / "body.html")
    snapshot["extensions"]["advisor"] = [
        dict(author_name="守密人", created_at="1924-11-07T23:46", question=f"润色 {i}",
             answer="海水退去，露出一级级通往海底的石阶。\n深处，另一座灯塔亮了起来。")
        for i in range(6)
    ]
    snapshot["extensions"]["guide"]["scene"].update(
        read_aloud="雾里亮起灯光。\n潮水退去。", openings=[dict(title="风暴", body="风暴到了。")])
    (folder / "sample.js").write_text("const bookSnapshot=" + json.dumps(snapshot) + ";")


@pytest.mark.parametrize("width,height", [(1440, 900), (1280, 800), (390, 844), (320, 700)])
def test_keeper_ink(story, tmp_path, width, height):
    build_sample(tmp_path, story.book(3))
    verify_book_view(tmp_path, width, height)


def verify_book_view(tmp_path, width, height):
    """使用真实合成帧。虚拟时钟会在入场动画的第一帧就做位置断言。"""
    shell = tmp_path / "shell.html"
    shell.write_text(f"""<!doctype html><meta charset="utf-8"><output>pending</output>
    <script>addEventListener('message',e=>document.querySelector('output').textContent=e.data)</script>
    <iframe width="{width}" height="{height}" src="body.html"></iframe>""")
    edge = Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge")
    executable = str(edge) if edge.exists() else _browser()
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pass  # 支持仅安装了浏览器的开发副本，保留原命令行路径。
    else:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(executable_path=executable, args=[
                "--disable-background-networking", "--host-resolver-rules=MAP * ~NOTFOUND",
            ])
            try:
                page = browser.new_page(viewport=dict(width=max(650, width+80), height=height+140),
                                        reduced_motion="no-preference", service_workers="block")
                page.goto(shell.as_uri())
                page.wait_for_function("document.querySelector('output').textContent !== 'pending'", timeout=45000)
                assert page.locator("output").text_content() == "PASS"
            finally:
                browser.close()
        return
    result = subprocess.run(
        [executable, "--headless", "--no-first-run", "--disable-sync",
         "--disable-background-networking", "--disable-component-update", "--disable-extensions",
         "--host-resolver-rules=MAP * ~NOTFOUND", f"--user-data-dir={tmp_path / 'profile'}",
         f"--window-size={max(650,width+80)},{height+140}", "--virtual-time-budget=16000",
         "--dump-dom", shell.as_uri()], cwd=tmp_path, text=True, capture_output=True, timeout=45)
    output = re.search(r"<output>(.*?)</output>", result.stdout, re.S)
    assert result.returncode == 0 and output, result.stderr[-500:]
    assert html.unescape(output[1]) == "PASS", html.unescape(output[1])
