#!/usr/bin/env python3
"""校验一个《帷幕》剧本包 zip 能否被站内导入流程识别。

用法：
    python3 validate_package.py 剧本名.veil-scenario.zip

检查项：
    必需文件 manifest.json / scenario.json；
    manifest.format == "veil-scenario-package"、version 不高于当前支持版本；
    narrative.json 存在时 schema_version 在 1–2 之间、至少有节点；
    图谱至少有地点节点与一条边（否则导入后建不出地图）；
    触发器统计（模块 ``triggers[]``），图片/文件型触发器的附件在包内；
    预设角色卡统计（``scenario.preset_characters[]``）：无名卡 / 重复 id / 未解析卡；
    条目路径安全（无绝对路径 / ``..``），解压体积与压缩比正常。

退出码：0 无 ERROR；1 存在 ERROR；2 文件读取失败。
"""
from __future__ import annotations

import argparse
import json
import re
import zipfile
from pathlib import Path
from typing import Any

PACKAGE_FORMAT = "veil-scenario-package"
PACKAGE_VERSION = 1
MANIFEST_NAME = "manifest.json"
SCENARIO_NAME = "scenario.json"
NARRATIVE_NAME = "narrative.json"
README_NAME = "README.md"
TREE_KINDS = {"act", "area", "location", "ending"}
MAX_UNCOMPRESSED = 256 * 1024 * 1024
MAX_ENTRY_BYTES = 128 * 1024 * 1024
MAX_ENTRIES = 20000
MAX_RATIO = 400

issues: list[dict[str, str]] = []


def issue(level: str, where: str, message: str) -> None:
    issues.append({"level": level, "where": where, "message": message})


def required_assets(scenario: dict, narrative: dict) -> set[str]:
    """构建和终检共用。仅将包内的相对路径视为文件，不把文件名、素材 id 当作路径。"""
    paths: set[str] = set()

    def walk(value: Any, field: str = "") -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                walk(item, key)
        elif isinstance(value, list):
            for item in value:
                walk(item, field)
        elif isinstance(value, str) and field not in {"content", "text", "body", "summary", "notes"}:
            path = value.strip().removeprefix("./")
            if path.startswith(("assets/", "trigger-content/")) and "\n" not in path:
                paths.add(path)

    walk(scenario)
    walk(narrative)
    if scenario.get("cover"):
        paths.add(str(scenario["cover"]))
    return paths


def check_assets(scenario: dict, narrative: dict, packaged: set[str], report=issue) -> None:
    for path in sorted(required_assets(scenario, narrative) - packaged):
        report("error", path, "引用的资源不在包内，检查封面、地图与附件路径")
    modules = scenario.get("modules") if isinstance(scenario.get("modules"), list) else []
    for module in modules:
        if not isinstance(module, dict) or not isinstance(module.get("triggers"), list):
            continue
        for trigger in module["triggers"]:
            if not isinstance(trigger, dict) or trigger.get("content_mode") not in ("image", "file"):
                continue
            path = str(trigger.get("asset_path") or trigger.get("asset") or "").removeprefix("./")
            if not path or not path.startswith(("assets/", "trigger-content/")) or "\n" in path:
                report("error", f"trigger {trigger.get('id')}", "图片/文件型触发器需要包内附件路径")


def _read_record(archive: zipfile.ZipFile, name: str) -> dict:
    try:
        record = json.loads(archive.read(name).decode("utf-8-sig"))
        if isinstance(record, dict):
            return record
    except (json.JSONDecodeError, UnicodeDecodeError):
        pass
    issue("error", name, "需要合法的 JSON 对象")
    return {}


def check_story(scenario: dict, narrative: dict, modules: list) -> None:
    """只做静态核对，分支条件能否同时达成仍要用原作推演。"""
    cards = [m for m in modules if isinstance(m, dict)]
    scenes = [m for m in cards if m.get("module_type") == "scene"]
    endings = [m for m in cards if m.get("module_type") == "ending"]
    if len(scenes) <= 1:
        issue("warn", SCENARIO_NAME, f"仅 {len(scenes)} 个场景，请核对是否漏拆了其他地点")
    if not endings and not scenario.get("allow_open_ending"):
        issue("warn", SCENARIO_NAME, "没有结局模块，请核对收束方式")
    for m in endings:
        if not m.get("visibility") or m["visibility"] == "public":
            issue("warn", f"ending {m.get('id')}", "结局可能公开，核对是否会提前泄露真相")
    for m in cards:
        if m.get("triggers") and m.get("module_type") != "scene":
            issue("warn", f"module {m.get('id')}", "触发器挂在非场景模块，运行时可能找不到")
    if not narrative:
        return
    start = narrative.get("start")
    origin = str(start.get("location_id") or "") if isinstance(start, dict) else str(start or "")
    nodes = {str(n.get("id")): n.get("kind") for n in narrative.get("nodes") or [] if isinstance(n, dict)}
    for kind in ("nodes", "edges"):
        for n in narrative.get(kind) or []:
            if isinstance(n, dict) and n.get("visibility") == "hidden" and not n.get("reveal_when"):
                issue("warn", f"{kind} {n.get('id')}", "隐藏条目缺少 reveal_when，若只给主持人请用 kp_only")
    if nodes.get(origin) not in ("act", "area", "location"):
        issue("warn", "narrative.start", "缺少有效起点，无法检查路线")
        return
    links: dict[str, set[str]] = {}
    for edge in narrative.get("edges") or []:
        if not isinstance(edge, dict) or edge.get("type") not in ("adjacent", "next", "leads_to", "portal"):
            continue
        a, b = str(edge.get("from")), str(edge.get("to"))
        if a not in nodes or b not in nodes:
            continue
        links.setdefault(a, set()).add(b)
        if edge.get("bidirectional", edge.get("type") == "adjacent"):
            links.setdefault(b, set()).add(a)
    reached = set()
    pending = [origin]
    while pending:
        key = pending.pop()
        if key in reached:
            continue
        reached.add(key)
        pending.extend(links.get(key, ()))
    for m in scenes + endings:
        key = str(m.get("scene_id") or m.get("id"))
        if key not in reached:
            issue("warn", f"module {key}", "从起点没有可达路线，请检查节点和单向边，防止导入时自动补路")


def validate(path: Path, stats: dict[str, int]) -> None:
    issues.clear()
    with zipfile.ZipFile(path) as archive:
        names = [info.filename.replace("\\", "/") for info in archive.infolist()]
        total = sum(info.file_size for info in archive.infolist())
        compressed = sum(max(int(info.compress_size), 1) for info in archive.infolist())

        if len(names) > MAX_ENTRIES or any(info.file_size > MAX_ENTRY_BYTES for info in archive.infolist()):
            issue("error", "package", "超过 20000 个条目或单个文件超过 128 MiB")
        if len(names) != len(set(names)):
            issue("error", "package", "包内有重名文件")
        for name in names:
            if not name or name.startswith("/") or re.match(r"^[A-Za-z]:", name) or ".." in name.split("/"):
                issue("error", name, "条目路径不安全（绝对路径或 ..）")
        if total > MAX_UNCOMPRESSED:
            issue("error", "package", f"解压后体积过大：{total} 字节")
        if compressed and total / compressed > MAX_RATIO and total > 8 * 1024 * 1024:
            issue("error", "package", "压缩比异常，疑似 zip 炸弹")
        if issues:
            return

        if MANIFEST_NAME not in names:
            issue("error", MANIFEST_NAME, "缺少 manifest.json，站内导入无法识别为剧本包")
            manifest = {}
        else:
            manifest = _read_record(archive, MANIFEST_NAME)
            if manifest.get("format") != PACKAGE_FORMAT:
                issue("error", MANIFEST_NAME, f"format={manifest.get('format')!r}，应为 {PACKAGE_FORMAT}")
            try:
                version = int(manifest.get("version") or 0)
            except (TypeError, ValueError):
                issue("error", MANIFEST_NAME, "version 不是整数")
                version = 0
            if version != PACKAGE_VERSION:
                issue("error", MANIFEST_NAME, f"version={version} 与当前支持版本不符，应为 {PACKAGE_VERSION}")

        scenario = {}
        if SCENARIO_NAME not in names:
            issue("error", SCENARIO_NAME, "缺少 scenario.json")
        else:
            scenario = _read_record(archive, SCENARIO_NAME)
            if not str(scenario.get("title") or "").strip():
                issue("warn", SCENARIO_NAME, "没有 title（导入后会用文件名兜底）")
            modules = scenario.get("modules") if isinstance(scenario.get("modules"), list) else []
            if not modules:
                issue("error", SCENARIO_NAME, "没有任何模块")
            stats["modules"] = len(modules)

        narrative = {}
        if NARRATIVE_NAME in names:
            narrative = _read_record(archive, NARRATIVE_NAME)
            try:
                schema_version = int(narrative.get("schema_version") or 1)
            except (TypeError, ValueError):
                issue("error", NARRATIVE_NAME, "schema_version 不是整数")
                schema_version = 1
            if schema_version < 1 or schema_version > 2:
                issue("error", NARRATIVE_NAME, f"schema_version={schema_version} 不受支持（1–2）")
            nodes = narrative.get("nodes") if isinstance(narrative.get("nodes"), list) else []
            edges = narrative.get("edges") if isinstance(narrative.get("edges"), list) else []
            if not nodes:
                issue("error", NARRATIVE_NAME, "图谱没有节点；导入后无法建图")
            if not any(node.get("kind") in TREE_KINDS for node in nodes if isinstance(node, dict)):
                issue("error", NARRATIVE_NAME, "图谱没有地点节点（act/area/location/ending）")
            if not edges:
                issue("warn", NARRATIVE_NAME, "图谱没有边；地点之间无法连通")
            node_ids = {str(node.get("id")) for node in nodes if isinstance(node, dict)}
            for index, edge in enumerate(edges, 1):
                if not isinstance(edge, dict):
                    continue
                if str(edge.get("from")) not in node_ids or str(edge.get("to")) not in node_ids:
                    issue("warn", f"{NARRATIVE_NAME} edges[{index}]", "端点不存在，导入时会被丢弃")
            stats.update(nodes=len(nodes), edges=len(edges))
        else:
            issue("warn", NARRATIVE_NAME, "没有图谱文件；导入后只有剧本模块，没有世界树")

        # 预设角色卡：无名卡在站内选卡列表里无法显示（会被静默丢弃），重复 id 会让两张
        # 卡混成一张，只有文件名的「未解析」卡能用但没有数值——三种都要在交付前看见。
        presets = scenario.get("preset_characters") if isinstance(scenario.get("preset_characters"), list) else []
        valid_presets = [card for card in presets if isinstance(card, dict) and str(card.get("name") or "").strip()]
        stats["preset_characters"] = len(valid_presets)
        seen_ids: set[str] = set()
        unparsed = 0
        for index, card in enumerate(presets, 1):
            where = f"{SCENARIO_NAME} preset_characters[{index}]"
            if not isinstance(card, dict):
                issue("error", where, "不是对象，站内导入会丢弃这张卡")
                continue
            name = str(card.get("name") or "").strip()
            if not name:
                issue("error", where, "缺少 name，站内导入会静默丢弃这张卡")
            card_id = str(card.get("id") or "").strip()
            if card_id and card_id in seen_ids:
                issue("error", where, f"id={card_id} 与前面的卡重复；房间按 id 绑定预设卡，会混成一张")
            if card_id:
                seen_ids.add(card_id)
            if card.get("unparsed"):
                unparsed += 1
        if unparsed:
            issue("warn", SCENARIO_NAME, f"{unparsed} 张预设角色卡只有文件名（unparsed），导入后需要补卡面数据")

        assets = [name for name in names if name not in {MANIFEST_NAME, SCENARIO_NAME, NARRATIVE_NAME, README_NAME} and not name.endswith("/")]
        stats["assets"] = len(assets)
        check_assets(scenario, narrative, set(assets))

        # 触发器只从模块上读（站内目录按 scene 模块遍历）：模块上没有触发器，
        # KP 就少了「按线索揭示 handout」这条路，图片/文件型还会缺附件。
        modules = scenario.get("modules") if isinstance(scenario.get("modules"), list) else []
        module_triggers = [
            trigger
            for module in modules
            if isinstance(module, dict) and isinstance(module.get("triggers"), list)
            for trigger in module["triggers"]
            if isinstance(trigger, dict)
        ]
        stats["triggers"] = len(module_triggers)
        check_story(scenario, narrative, modules)


def main() -> int:
    parser = argparse.ArgumentParser(description="校验《帷幕》剧本包 zip")
    parser.add_argument("package", help="剧本包 zip 路径")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出检查结果")
    args = parser.parse_args()
    stats: dict[str, int] = {}
    read_error = False
    try:
        validate(Path(args.package), stats)
    except (zipfile.BadZipFile, OSError, RuntimeError, KeyError) as exc:
        issue("error", "package", f"读取剧本包失败：{exc}")
        read_error = True

    errors = [item for item in issues if item["level"] == "error"]
    warns = [item for item in issues if item["level"] == "warn"]
    if args.json:
        print(json.dumps({"errors": errors, "warnings": warns, "stats": stats}, ensure_ascii=False, indent=2))
    else:
        for key, label in (("modules", "模块"), ("nodes", "节点"), ("edges", "边"),
                           ("preset_characters", "预设角色卡"), ("assets", "资源"), ("triggers", "触发器")):
            if key in stats:
                print(f"{label} {stats[key]}")
        for item in errors + warns:
            print(f"[{item['level'].upper():5}] {item['where']}: {item['message']}")
        print(f"ERROR {len(errors)} / WARN {len(warns)}")
    return 2 if read_error else int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
