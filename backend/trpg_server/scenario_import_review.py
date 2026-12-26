"""下载离线技能，以及审核未发布的导入任务。这里不调用模型或写正式剧本。"""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from trpg_server.config.paths import BASE_DIR
from trpg_server.scenario_package import PACKAGE_INTERMEDIATE, STAGED_ASSETS_DIR
from trpg_server.security import safe_join

# 仅分发维护中的工具、文档和教学素材，避免夹带制作稿、缓存或用户资料。
SKILL_FILES = (
    "SKILL.md",
    "references/bundle-schema.md",
    "references/prompts.md",
    "references/example-bundle-triggers.json",
    "references/example-assets/ticket.txt",
    "scripts/validate_bundle.py",
    "scripts/build_package.py",
    "scripts/validate_package.py",
    "scripts/preview_package.py",
)
IMAGE_MIMES = {".jpeg": "image/jpeg", ".jpg": "image/jpeg", ".png": "image/png",
               ".webp": "image/webp", ".gif": "image/gif"}


def skill_archive() -> BytesIO:
    root = BASE_DIR / "skills" / "scenario-import"
    result = BytesIO()
    with ZipFile(result, "w", compression=ZIP_DEFLATED) as archive:
        for name in SKILL_FILES:
            archive.write(safe_join(root, name), f"scenario-import/{name}")
        archive.write(BASE_DIR / "LICENSE", "scenario-import/LICENSE")
    result.seek(0)
    return result


def staged_names(store, job_id):
    meta = store.load_intermediate(job_id, PACKAGE_INTERMEDIATE, {}) or {}
    return meta.get("assets") or []


def review_image(store, job_id, index):
    # URL 仅传清单序号。文件名由服务端已暂存的清单决定，绝不从用户 URL 拼路径。
    names = staged_names(store, job_id)
    if not 0 <= index < len(names):
        return None
    name = names[index]
    mime = IMAGE_MIMES.get(Path(name).suffix.lower())
    if not mime:
        return None
    root = Path(store.root) / job_id / "intermediate" / STAGED_ASSETS_DIR
    path = safe_join(root, name)
    return (path, mime) if path.is_file() else None


def _objects(seq):
    return [row for row in seq if isinstance(row, dict)] if isinstance(seq, list) else []


def review_details(store, job):
    """仅在任务所有人的单条详情里给出路线与附件清单，不写回剧本或轮询列表。"""
    job_id = job["id"]
    graph = store.load_intermediate(job_id, "narrative", {}) or {}
    start = graph.get("start") if isinstance(graph.get("start"), dict) else {}
    meta = graph.get("meta") if isinstance(graph.get("meta"), dict) else {}
    repair = meta.get("repair") if isinstance(meta.get("repair"), dict) else {}
    nodes = _objects(graph.get("nodes"))
    edges = _objects(graph.get("edges"))
    routes = [
        {key: edge.get(key) for key in ("from", "to", "type", "bidirectional", "condition", "hard")}
        for edge in edges if edge.get("type") in ("adjacent", "portal", "next", "leads_to")
    ]
    return {
        "assets": staged_names(store, job_id),
        "repairs": [{key: action.get(key) for key in ("target", "action")}
                    for action in _objects(repair.get("applied"))],
        "start": {"location_id": start.get("location_id"), "public_intro": start.get("public_intro")},
        "nodes": [{key: node.get(key) for key in ("id", "kind", "title", "completion")} for node in nodes],
        "routes": routes,
        "edges": len(edges),
    }
