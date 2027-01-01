"""进度列表保持登录和归属校验。进度与审核分开读取。"""
import gzip
import json
import os

import pytest
from flask import Flask

from trpg_server import scenario_import_jobs as jobs
from trpg_server.json_store import write_json_atomic
from trpg_server.routes import scenario_imports


@pytest.fixture
def lab(tmp_path):
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="fixture")
    store = jobs.ImportJobStore(tmp_path)
    app.extensions["scenario_import_store"] = store
    app.register_blueprint(scenario_imports.bp)
    for i in range(18):
        store.update(str(i), id=str(i), owner_id=1 + i % 2, created_at=i, status="done",
                     progress=100, current_stage="embedding", source_filename="资料" + str(i),
                     metadata={"title": "示例", "mode": "package", "private": "排除"},
                     stage_meta={"message": "已完成", "debug": "排除", "processedChunks": 8, "totalChunks": 8},
                     preview={"title": "完整预览"}, embedding=[1], source_summary={"issues": i})
    return app.test_client(), store


def signin(client, uid):
    with client.session_transaction() as session:
        session["user_id"] = uid


def test_progress_and_full_review_are_separate(lab, monkeypatch):
    client, store = lab
    url = "/api/scripts/import/jobs"
    query = url + "?view=progress"
    assert client.get(query).status_code == 401
    monkeypatch.setattr(scenario_imports, "review_details", lambda *args: {"ready": True})
    for uid in (1, 2, 1):
        signin(client, uid)
        response = client.get(query, headers={"Accept-Encoding": "gzip"})
        assert response.cache_control.private and response.cache_control.no_store
        payload = json.loads(gzip.decompress(response.data))["data"]
        assert [int(item["id"]) for item in payload] == list(range(15 + uid, -1, -2))
        assert all(set(row) == {"id", "progress", "status", "source_filename",
                                "current_stage", "metadata", "stage_meta"} for row in payload)
        assert payload[0]["metadata"] == {"title": "示例", "mode": "package"}
        assert payload[0]["stage_meta"] == {"message": "已完成", "processedChunks": 8, "totalChunks": 8}
        old = client.get(url).get_json()["data"][0]
        assert "source_summary" in old and "preview" not in old and "embedding" not in old
        res = client.get("/api/scripts/import/16")
        if uid == 1:
            assert res.get_json()["data"]["preview"]["title"] == "完整预览"
        else:
            assert res.status_code == 404


def test_scan_reads_only_changed_files_and_rechecks_owner(lab, monkeypatch):
    client, store = lab
    reads = []
    get = jobs.read_json
    def trace(path, **kwargs):
        reads.append(path.name)
        return get(path, **kwargs)
    monkeypatch.setattr(jobs, "read_json", trace)
    one = store.list_progress("1")
    one[0]["metadata"]["mode"] = "edited"
    assert len(reads) == 18 and len(store.list_progress("2")) == 9
    assert store.list_progress("1")[0]["metadata"]["mode"] == "package"
    assert len(reads) == 18
    path = store.root / "16" / "job.json"
    stamp = path.stat()
    write_json_atomic(path, {**get(path), "owner_id": 2})
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert path.stat().st_size == stamp.st_size
    assert len(store.list_progress("1")) == 8 and len(store.list_progress("2")) == 10
    assert len(reads) == 19
    assert store.discard("16") and len(store.list_progress("2")) == 9
    store.update("2", status="failed", error="重新选择文件")
    assert next(j for j in store.list_progress("1") if j["id"] == "2")["error"] == "重新选择文件"


def test_progress_memory_is_bounded_and_never_contains_preview(lab):
    _, store = lab
    store.update("1", error="大" * 2000)
    assert any(len(j.get("error", "")) == 2000 for j in store.list_progress("2"))
    assert len(store._progress_index) == 17
    assert all(len(entry[3]) <= 4096 and b"preview" not in entry[3] for entry in store._progress_index.values())


def test_watch_is_small_until_done_and_requires_owner(lab, monkeypatch):
    client, store = lab
    url = "/api/scripts/import/16?view=watch"
    assert client.get(url).status_code == 401
    signin(client, 2)
    assert client.get(url).status_code == 404
    signin(client, 1)
    monkeypatch.setattr(scenario_imports, "review_details", lambda *args: {"ready": True})
    for status in ("pending", "processing", "failed", "cancelled", "published", "done"):
        store.update("16", status=status, error="重试", stage_meta={"processedChunks": 3, "totalChunks": 9})
        response = client.get(url)
        assert response.status_code == 200 and response.cache_control.private and response.cache_control.no_store
        row = response.get_json()["data"]
        assert row["stage_meta"] == {"processedChunks": 3, "totalChunks": 9}
        assert row["status"] == status and row["error"] == "重试"
        if status == "done":
            assert row["review"]["ready"] and row["preview"]["title"] == "完整预览"
        else:
            assert not {"preview", "source_summary", "owner_id", "embedding", "review"}.intersection(row)
