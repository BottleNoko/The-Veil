"""在临时目录里用纯标准库运行发给作者的脚本和教学示例。"""
import base64
import json
import shutil
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest


SKILL = Path(__file__).resolve().parents[1] / "skills" / "scenario-import"
PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGNgmNkBAAG+ASJvIbLsAAAAAElFTkSuQmCC"


@pytest.fixture
def run(tmp_path):
    shutil.copytree(SKILL / "scripts", tmp_path / "scripts")
    refs = SKILL / "references"
    shutil.copyfile(refs / "example-bundle-triggers.json", tmp_path / "book.json")
    shutil.copytree(refs / "example-assets", tmp_path / "assets")

    def invoke(script, *args, status=0):
        cmd = [sys.executable, "-IBS", "-X", "utf8", f"scripts/{script}.py", *args]
        if script != "preview_package":
            cmd.append("--json")
        result = subprocess.run(cmd, cwd=tmp_path, capture_output=True, encoding="utf-8", timeout=20)
        assert result.returncode == status, result.stdout + result.stderr
        if script != "preview_package":
            return json.loads(result.stdout)

    return invoke


def test_portable_skill_round_trip_and_preview(tmp_path, run):
    source = json.loads((tmp_path / "book.json").read_text(encoding="utf-8"))
    (tmp_path / "assets" / "private.pdf").write_bytes(b"KP only")
    (tmp_path / "cover.png").write_bytes(base64.b64decode(PNG))
    run("validate_bundle", "book.json", "--fix", "-o", "fixed.json")
    built = run("build_package", "fixed.json", "--assets", "assets", "--cover", "cover.png", "-o", "book.zip")
    assert any(w["where"] == "assets/private.pdf" for w in built["warnings"])
    checked = run("validate_package", "book.zip")
    assert checked["stats"]["triggers"] == built["triggers"] == 1
    with ZipFile(tmp_path / "book.zip") as package:
        scenario = json.loads(package.read("scenario.json"))
        graph = json.loads(package.read("narrative.json"))
        modules = {m["id"]: m for m in scenario["modules"]}
        assert modules["intro"]["module_type"] == "opening" and modules["intro"]["fixed_opening"]
        assert "scene_id" not in modules["intro"]
        assert graph["start"] == source["narrative"]["start"]
        assert graph["topology_source"] == "author"
        trigger, = modules["102"]["triggers"]
        assert trigger["asset"] == "./assets/ticket.txt"
        assert not trigger["repeatable"] and trigger["visibility"] == "player_visible"
        assert package.read("assets/ticket.txt") == (tmp_path / "assets" / "ticket.txt").read_bytes()
        assert "assets/private.pdf" not in package.namelist()
        assert package.read(scenario["cover"]) == base64.b64decode(PNG)

    run("preview_package", "book.zip", "-o", "kp.html")
    public, keeper = (tmp_path / "kp.html").read_text(encoding="utf-8").split('<details id="kp">')
    assert modules["intro"]["content"] in public and modules["shift"]["content"] not in public
    assert modules["shift"]["content"] in keeper and trigger["condition"] in keeper
    assert f"data:image/png;base64,{PNG}" in keeper


def test_missing_handout_blocks_build_and_final_check(tmp_path, run):
    run("build_package", "book.json", "--assets", "assets", "-o", "good.zip")
    with ZipFile(tmp_path / "good.zip") as package, ZipFile(tmp_path / "broken.zip", "w") as broken:
        for name in package.namelist():
            if name != "assets/ticket.txt":
                broken.writestr(name, package.read(name))
    checked = run("validate_package", "broken.zip", status=1)
    built = run("build_package", "book.json", "-o", "missing.zip", status=1)
    for report in (checked, built):
        assert any(e["where"] == "assets/ticket.txt" for e in report["errors"])
    assert not (tmp_path / "missing.zip").exists()


def test_package_warns_about_broken_paths_and_public_endings(tmp_path, run):
    run("build_package", "book.json", "--assets", "assets", "-o", "good.zip")
    with ZipFile(tmp_path / "good.zip") as package, ZipFile(tmp_path / "wrong.zip", "w") as broken:
        for name in package.namelist():
            data = package.read(name)
            if name == "narrative.json":
                graph = json.loads(data)
                graph["edges"] = [e for e in graph["edges"] if e["type"] != "leads_to"]
                data = json.dumps(graph)
            elif name == "scenario.json":
                scenario = json.loads(data)
                next(m for m in scenario["modules"] if m["module_type"] == "ending")["visibility"] = "public"
                data = json.dumps(scenario)
            broken.writestr(name, data)
    report = run("validate_package", "wrong.zip")
    assert {w["where"] for w in report["warnings"]} >= {"module shore", "ending shore"}
