#!/usr/bin/env python3
"""把帷幕 ZIP 读成离线、含剧透的主持人预览。只读归档，不解压到磁盘。"""
import argparse
import base64
import json
import zipfile
import zlib
from html import escape
from pathlib import Path

MIB = 1024 * 1024
VISIBILITY = {"public": "公开", "player_visible": "玩家可见", "kp": "仅主持人", "kp_only": "仅主持人"}
STYLE = """
*{box-sizing:border-box}html{color:#213a37;background:#f4f1e8;font:16px/1.75 system-ui,sans-serif}
body{max-width:880px;margin:0 auto;padding:30px 5vw 80px;overflow-wrap:anywhere}
header{border-top:4px solid #24554e;padding-top:1em}small,aside{font-size:.86rem;color:#5c706e}
h1,h2,h3,blockquote{font-family:Georgia,"Songti SC",serif;line-height:1.55}
h1{font-size:clamp(1.9rem,6vw,3.2rem);margin:.26em 0}h2{margin:1.5em 0 .5em}
h3{margin:0 0 .4em}p,blockquote{white-space:pre-wrap;margin:.5em 0}
blockquote{padding:1.3em;border-left:4px solid #d6af74;background:#fffdf8;font-size:1.12rem;line-height:2}
details{background:#fffdf8;border-radius:8px;border:1px solid #dedacc;margin:.65em 0;padding:0 1em}
summary{cursor:pointer;padding:.9em 0;font-weight:bold;color:#22574d}
summary:hover,a:hover{color:#a54825}details[open]>summary{margin-bottom:.8em;border-bottom:1px solid #dedacc}
#kp{background:none;padding:0;border:0}#kp>summary{background:#224c46;color:white;border-radius:8px;padding:1em}
nav{display:flex;flex-wrap:wrap;gap:.45em}a{color:#24584d;font-size:.92rem;text-underline-offset:.24em;padding:.3em}
article,section{margin:.9em 0;padding:.85em 1em;background:#fffdf8;border-radius:8px}
article{border-top:2px solid #dab377}aside{color:#89421c;padding:.9em 0}
img{max-width:100%;max-height:82vh;display:block;margin:.7em auto;background:white;border-radius:4px}
@media(max-width:550px){body{padding:20px 4vw 60px}article,section,details{padding:0.6em}summary{padding:.5em 0}}
"""


def text(value):
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)
    return escape(str(value if value is not None else ""))


def visibility(entry):
    value = str(entry.get("visibility") or "未标注")
    return text(VISIBILITY.get(value, value))


def objects(items):
    return [item for item in items or [] if isinstance(item, dict)]


def read_object(z, key):
    entry = z.getinfo(key)
    if entry.file_size > 8 * MIB or entry.compress_type not in (0, 8):
        raise ValueError(f"{key} 超过 8 MiB 或压缩方式不支持")
    obj = json.loads(z.read(entry).decode("utf-8-sig"))
    if not isinstance(obj, dict):
        raise ValueError(f"{key} 应为 JSON 对象")
    return obj


def picture(z, path, budget):
    # 仅嵌入栅格图像，绝不把源文件路径直接写入浏览器的 src 或 href。
    name = str(path or "").removeprefix("./")
    try:
        entry = z.getinfo(name)
    except KeyError:
        return f'<aside>附件未在包中找到 · {text(name)}</aside>'
    if entry.file_size > min(8 * MIB, budget[0]) or entry.compress_type not in (0, 8):
        return f'<aside>附件较大或压缩方式不支持，请在包内核对 · {text(name)}</aside>'
    data = z.read(entry)
    budget[0] -= len(data)
    if name.lower().endswith(".txt") and len(data) <= 65536:
        try:
            return f'<blockquote>{text(data.decode("utf-8-sig"))}</blockquote>'
        except UnicodeDecodeError:
            pass
    if data.startswith(b"\xff\xd8\xff"):
        mime = "jpeg"
    elif data.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "png"
    elif data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        mime = "webp"
    else:
        return f'<p>请在包内核对附件 · {text(name)}</p>'
    return f'<img loading="lazy" alt="{text(name)}" src="data:image/{mime};base64,{base64.b64encode(data).decode()}">'


def render(z):
    entries = z.infolist()
    if len(entries) > 4096 or sum(i.file_size for i in entries) > 256 * MIB:
        raise ValueError("包内容超过 256 MiB 或 4096 个条目")
    if len(z.namelist()) != len(set(z.namelist())):
        raise ValueError("包中存在重名文件")
    manifest = read_object(z, "manifest.json")
    if manifest.get("format") != "veil-scenario-package" or manifest.get("version") != 1:
        raise ValueError("仅支持帷幕剧本包 v1")
    s = read_object(z, "scenario.json")
    g = read_object(z, "narrative.json") if "narrative.json" in z.namelist() else {}
    modules = objects(s.get("modules"))
    nodes = {str(n["id"]): n for n in objects(g.get("nodes"))}
    edges = objects(g.get("edges"))
    start = g.get("start") or s.get("start") or {}
    scenes = [m for m in modules if m.get("module_type") == "scene"]
    endings = [m for m in modules if m.get("module_type") == "ending"]
    triggers = [(m, t) for m in modules for t in objects(m.get("triggers"))]
    trigger_index = {id(t): index for index, (_, t) in enumerate(triggers, 1)}
    maps = s.get("map_config") or {}
    intro = start.get("public_intro")
    if isinstance(intro, list):
        intro = "\n".join(str(line) for line in intro)
    if not intro:
        intro = next((m.get("content") for m in modules if m.get("module_type") == "opening"
                      and m.get("visibility") == "public" and
                      (not start.get("opening_module_id") or m.get("id") == start["opening_module_id"])), None)
    if not modules or len(modules) + len(edges) + len(nodes) + len(maps) + len(triggers) > 15000:
        raise ValueError("模块缺失或条目过多")
    budget = [40 * MIB]
    title = text(s.get("title") or "未命名剧本")
    html = [f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>{title} · 主持人预览</title><style>{STYLE}</style><body id="top">
<header><small>帷幕　/　离线备团预览</small><h1>{title}</h1>
<small>{text(s.get("ruleset_id") or "未指定规则集")}　·　{len(scenes)} 个场景　·　{len(triggers)} 条触发器　·　{len(endings)} 个结局</small></header>
<aside>仅供主持人本地核对。文件内含完整剧透，请勿转发给玩家。折叠内容仍可读取。</aside>
<h2>公开开场</h2><blockquote>{text(intro or '未指定公开开场，请在发布前核对。')}</blockquote>
<details id="kp"><summary>展开主持人资料　·　含剧情真相</summary>
<nav><a href="#scenes">场景与路线</a><a href="#handouts">发放时机</a><a href="#maps">地图</a><a href="#ends">结局</a><a href="#notes">其他资料</a></nav>
<aside>发布前请核对剧本库的预览、导出权限。房内按进度发放的内容，可能在库内提前可见。</aside>
<section>起点编号　{text(start.get('location_id') or '未指定')}<p>{text(s.get("notes"))}</p></section>"""]
    used = 0

    def add(part):
        nonlocal used
        used += len(part)
        if used > 80 * MIB:
            raise ValueError("预览过长，请精简剧本后重试")
        html.append(part)

    def label(key):
        key = str(key)
        return text(str(nodes.get(key, {}).get("title", key))[:120])

    def condition(raw):
        if isinstance(raw, dict) and len(raw) == 1:
            key, value = next(iter(raw.items()))
            if key == "clue":
                return "已确认「" + label(value) + "」"
            if key == "not":
                return "不满足（" + condition(value) + "）"
            if key in ("any", "all") and isinstance(value, list):
                return "（" + (" 或 " if key == "any" else " 且 ").join(map(condition, value)) + "）"
        return text(raw) or "未指定条件"

    if s.get("cover"):
        add("<details><summary>检查封面</summary>" + picture(z, s["cover"], budget) + "</details>")
    routes, entrances = {}, {}
    for e in edges:
        if e.get("type") in ("adjacent", "portal", "next", "leads_to"):
            a, b = str(e["from"]), str(e["to"])
            routes.setdefault(a, []).append((b, e))
            entrances.setdefault(b, []).append((a, e))
            if e.get("bidirectional", e["type"] == "adjacent"):
                routes.setdefault(b, []).append((a, e))
                entrances.setdefault(a, []).append((b, e))

    def module(m):
        key = str(m.get("scene_id") or m.get("id"))
        node = nodes.get(key, {})
        add(f'<details><summary>{text(m.get("title"))}　<small>{text(m.get("id"))}</small></summary>')
        source = m.get("source_ref")
        if isinstance(source, dict) and source.get("pdf_pages"):
            source = "PDF 第 " + str(source["pdf_pages"]) + " 页"
        elif isinstance(source, dict):
            first = source.get("line_start")
            source = (f'原文 {first}–{source.get("line_end") or first} 行' if first else
                      source.get("section") or source.get("document") or "")
        add(f'<small>{visibility(m)}　{text(source)}</small>')
        for attr, caption in (("reveal_when", "揭示条件"), ("completion", "完成条件")):
            if node.get(attr):
                add(f'<p><b>{caption}</b>　{condition(node[attr])}</p>')
        add(f'<p>{text(m.get("content") or m.get("summary"))}</p>')
        for t in objects(m.get("triggers")):
            add(f'<a href="#handout-{trigger_index[id(t)]}">查看资料 · {text(t.get("display_name") or t.get("keyword"))}</a>')
        if m.get("module_type") == "ending":
            for origin, edge in entrances.get(key, []):
                add(f'<p>从「{label(origin)}」进入　<small>{condition(edge.get("condition"))}</small></p>')
        for target, edge in routes.get(key, []):
            add(f'<p>→ {label(target)}　<small>{condition(edge.get("condition"))}</small></p>')
        add("</details>")

    add('<h2 id="scenes">场景与路线</h2>')
    for m in scenes:
        module(m)
    add('<h2 id="handouts">发放时机</h2><small>按包内模块排列，实际发放以条件为准。</small>')
    for index, (m, t) in enumerate(triggers, 1):
        add(f'<article id="handout-{index}"><small>{text(m.get("title"))}　·　{visibility(t)}'
            f'　·　{"可重复" if t.get("repeatable") else "仅一次"}</small>'
            f'<h3>{text(t.get("display_name") or t.get("keyword"))}</h3>'
            f'<p>{condition(t.get("condition"))}</p><p>{text(t.get("content") or t.get("text"))}</p>')
        if t.get("asset"):
            add(picture(z, t["asset"], budget))
        add('</article>')
    if not triggers:
        add("<p>没有登记发放资料。</p>")
    add('<h2 id="maps">地图</h2>')
    backgrounds = {str(a.get("id")): a.get("url") for a in objects(s.get("assets"))}
    groups = {}
    for key, conf in maps.items():
        url = conf.get("background_url") or backgrounds.get(str(conf.get("background_asset_id")))
        groups.setdefault((url, conf.get("title")), []).append(label(key))
    for (url, name), places in groups.items():
        add(f'<article><h3>{text(name or "地图底图")}</h3><p>{"、".join(places)}</p>')
        add(picture(z, url, budget) + "</article>")
    if not groups:
        add("<p>没有配置场景底图。</p>")
    add('<h2 id="ends">结局</h2>')
    for m in endings:
        module(m)
    if not endings:
        add("<p>没有独立结局模块。</p>")
    add('<h2 id="notes">其他资料</h2>')
    for m in modules:
        if m.get("module_type") not in ("scene", "ending"):
            module(m)
    add('</details><a href="#top">返回顶部 ↑</a></body></html>')
    return "".join(html)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.output.suffix.lower() != ".html" or args.package.resolve() == args.output.resolve():
            raise ValueError("请指定单独的 .html 输出文件")
        if args.package.stat().st_size > 256 * MIB:
            raise ValueError("ZIP 超过 256 MiB")
        with zipfile.ZipFile(args.package) as z:
            result = render(z)
        args.output.write_text(result, encoding="utf-8")
    except (OSError, zipfile.BadZipFile, RuntimeError, ValueError, KeyError, TypeError, AttributeError, zlib.error) as exc:
        parser.error(f"无法生成预览，请先校验剧本包。{exc}")
    print(f"已生成主持人预览（含剧透） {args.output}")


if __name__ == "__main__":
    main()
