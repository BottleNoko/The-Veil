"""Exercise the shipped React home, room seats, socket consumer and keeper UI offline."""
from pathlib import Path
import shutil
import json
from unittest.mock import patch

import pytest

from test_human_kp_ink import ROOT, build_sample, game, story, table, verify_book_view
from test_human_kp_p1 import BASE


def test_membership_evidence(game):
    """Exercise the actual room API rather than inferring appointment from a push."""
    def view(uid):
        room = game.call(uid, BASE + "?message_limit=0")["data"]
        member = next(m for m in room["members"] if str(m["user_id"]) == str(uid))
        return room["kp_revision"], member.get("kp_seat"), member.get("kp_since")

    before = view(1)
    game.call(1, "kp/claim", {})
    owner = view(1)
    assert owner[0] > before[0] and owner[1] == "primary" and owner[2]
    assert game.call(2, "kp/claim", {})["data"]["pending"]
    pending = view(2)
    assert not pending[1] and not pending[2]
    game.call(1, "kp/requests/2/approve", {})
    approved = view(2)
    assert approved[0] > pending[0] and approved[1] == "assistant" and approved[2]
    assert view(1)[2] == owner[2]
    game.call(2, "kp/step-down", {})
    left = view(2)
    assert not left[1]
    game.call(2, "kp/claim", {})
    game.call(1, "kp/requests/2/approve", {})
    again = view(2)
    assert again[0] > left[0] and again[1] and again[2] and again[2] != approved[2]


def build_desk(folder, snapshot):
    from trpg_server.ruleset import get_plugin
    build_sample(folder, snapshot)
    with patch("trpg_server.plugins.plugin_registry") as registry:
        registry.return_value.loaded_ids.return_value = ["veil-map"]
        workspace = get_plugin("coc7").workspace.to_dict()
    with (folder / "sample.js").open("a") as fp:
        fp.write("const workspace=" + json.dumps(workspace) + ";")
    js = ROOT / "dist/public/js"
    for asset in ("rooms.js", "reading.js", "workspace.js", "avatar-utils.js", "dom-utils.js", "generated/templates.js"):
        shutil.copyfile(js / asset, folder / Path(asset).name)
    # Run the actual navigation toggle without booting the authenticated application.
    main = (js / "main.js").read_text()
    (folder / "navigation.js").write_text(main[main.index("function initSidebarToggle()"):])
    stage = (js / "immersive/illustration.js").read_text().split('stage.innerHTML = ' + chr(96), 1)[1].split(chr(96), 1)[0]
    page = (ROOT / "tests/tools/human_kp_desk.html").read_text().replace("<!-- stage -->", stage)
    (folder / "body.html").write_text(page)


@pytest.mark.parametrize("width,height", [(3840, 2160), (2560, 1440), (2512, 1320), (1920, 1080),
                                          (1440, 900), (1280, 800), (390, 844)])
def test_keeper_desk(story, tmp_path, width, height):
    build_desk(tmp_path, story.book(3))
    verify_book_view(tmp_path, width, height)
