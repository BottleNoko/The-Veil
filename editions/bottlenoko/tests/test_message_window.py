"""长记录索引和事务回归。只使用临时房间。"""
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from test_return_window import reference
from trpg_server import json_store as store
from trpg_server.props import policy
from trpg_server.room_ops import message_window as window, storage, visibility as vis


ROOM = dict(creator_id=1, members=[
    dict(user_id=uid, is_active=True, status="active", is_spectator=uid == 3)
    for uid in (1, 2, 3, 4)
])


@pytest.fixture
def history(tmp_path):
    rows = [dict(id=str(i), type="player", content=("中文\n  {✨}]\\[" * 32) + str(i),
                 metadata={"attachments": [{"data": ["x", 2]}]}) for i in range(750)]
    store.write_json_atomic(tmp_path / "messages.json", rows)
    return rows


def test_coalesced_reads_hold_no_content_or_response(tmp_path, history):
    calls = []
    gate = threading.Barrier(6)

    def read(path):
        calls.append(path)
        return storage._read_messages(path)

    def fetch(_):
        gate.wait(timeout=5)
        return window.recent(tmp_path, read)

    with ThreadPoolExecutor(6) as pool:
        views = list(pool.map(fetch, range(6)))
    assert len(calls) == 1
    assert sum(int(partial) for _, partial in views) == 5
    assert all(rows[-100:] == history[-100:] for rows, _ in views)
    views[0][0][-1]["metadata"]["x"] = "private"
    assert window.recent(tmp_path, read)[0][-1] == history[-1]
    assert len(calls) == 1
    cached, _ = window._index(tmp_path / "messages.json")
    assert set(vars(cached)) == {"offset", "lock"}
    assert window._window.cache_info().maxsize <= 64


@pytest.mark.parametrize("mode", ["mixed", "private", "no-id", "large"])
def test_visible_page_matches_whole_file_after_warmup(tmp_path, history, mode):
    for i, msg in enumerate(history):
        if mode == "mixed":
            msg.update([{}, {"private": True}, {"metadata": {"kp_only": True}},
                        {"type": "kp_whispers"}, {"metadata": {"revealed_to": [2]}},
                        {"revealed_to": [3]}, {"id": ""}, {"id": "old"}][i % 8])
        if mode == "private" and i > 430:
            msg["metadata"] = {"revealed_to": [4]}
        if mode == "no-id" and i > 430:
            msg.pop("id")
    if mode == "large":
        history[-1]["content"] *= 1200
    store.write_json_atomic(tmp_path / "messages.json", history)
    for uid in [1, 4, 2, 3, 1]:
        visible = policy.filter_messages(history, None if uid == 3 else uid, is_kp=uid == 1)
        for limit, cursor in [(50, None), (100, None), (50, "700"), (50, "132"), (1, "old"),
                              (1, "404"), (10, "gone")]:
            assert vis.visible_page(tmp_path, ROOM, uid, limit, cursor) == reference(visible, limit, cursor)
        assert vis.visible_messages(tmp_path, ROOM, uid) == visible


def test_rollback_same_size_and_timestamp_is_reindexed(tmp_path, history):
    path = tmp_path / "messages.json"
    assert window.recent(tmp_path, storage._read_messages)[0] == history
    old = path.stat()
    for row in history:
        row["content"] = row["content"].replace("中文", "新版")
    store.write_json_atomic(path, history)
    os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns))
    assert path.stat().st_size == old.st_size
    rows, partial = window.recent(tmp_path, storage._read_messages)
    assert not partial and rows == history
    assert window.recent(tmp_path, storage._read_messages)[1]


@pytest.mark.parametrize("formatting", ["compact", "lf", "crlf", "nonstandard"])
def test_append_preserves_legacy_and_native_layout(tmp_path, history, formatting):
    path = tmp_path / "messages.json"
    params = dict(ensure_ascii=False, indent={"compact": None, "nonstandard": 4}.get(formatting, 2))
    nl = "\r\n" if formatting == "crlf" else "\n"
    def encode(rows):
        return (json.dumps(rows, **params) + "\n").replace("\n", nl).encode("utf8")
    path.write_bytes(encode(history))
    for i in range(3):
        msg = dict(id=f"new-{i}", content="小船\n  {☂\r\n", metadata={"空行": [{}, []]})
        assert storage.append_message(tmp_path, msg) is msg
        history.append(msg)
        assert storage._read_messages(tmp_path) == history
        if formatting in ("lf", "crlf"):
            assert path.read_bytes() == encode(history)
            assert window.recent(tmp_path, storage._read_messages)[1]


@pytest.mark.parametrize("invalid", [None, False, 7, {"legacy": ["上一条消息"]}, {"legacy": "夜" * 60000}])
def test_invalid_history_root_is_not_replaced_with_a_new_list(tmp_path, invalid):
    path = tmp_path / "messages.json"
    store.write_json_atomic(path, invalid)
    original = path.read_bytes()
    with pytest.raises(ValueError, match="房间消息"):
        storage.append_message(tmp_path, {"id": "next"})
    with pytest.raises(ValueError, match="房间消息"):
        storage.mutate_messages(tmp_path, lambda rows: pytest.fail("invalid root passed to mutator"))
    assert path.read_bytes() == original
    assert not list(tmp_path.glob("*.lock"))


@pytest.mark.parametrize("empty_file", [False, True])
def test_first_message_allows_missing_history_or_empty_array(tmp_path, empty_file):
    if empty_file:
        store.write_json_atomic(tmp_path / "messages.json", [])
    row = {"id": "first", "content": "启程"}
    assert storage.append_message(tmp_path, row) == row
    assert storage._read_messages(tmp_path) == [row]


def test_malformed_prefix_does_not_become_visible_or_rewritten(tmp_path, history):
    path = tmp_path / "messages.json"
    vis.visible_page(tmp_path, ROOM, 1, 50)
    raw = b"!" + path.read_bytes()[1:]
    path.write_bytes(raw)
    with pytest.raises(ValueError):
        vis.visible_page(tmp_path, ROOM, 2, 50)
    with pytest.raises(ValueError):
        storage.append_message(tmp_path, {"id": "next"})
    assert path.read_bytes() == raw


@pytest.mark.parametrize("stage", ["fsync", "replace", "serialize", "copy"])
def test_error_leaves_original_no_temp(tmp_path, history, monkeypatch, stage):
    path = tmp_path / "messages.json"
    original = path.read_bytes()
    vis.visible_page(tmp_path, ROOM, 2, 50)
    def fail(*args):
        raise OSError("expected temporary failure")
    msg = dict(id="new")
    if stage == "replace":
        monkeypatch.setattr(store, "replace_with_retry", fail)
    if stage == "fsync":
        monkeypatch.setattr(store.os, "fsync", fail)
    if stage == "serialize":
        msg["bad"] = set()
    if stage == "copy":
        monkeypatch.setattr(window.shutil, "copyfileobj", lambda *a, **kw: None)
    with pytest.raises((OSError, TypeError)):
        storage.append_message(tmp_path, msg)
    assert path.read_bytes() == original
    assert not list(tmp_path.glob("*.tmp"))
    assert not list(tmp_path.glob("*.lock"))


def test_concurrent_writes_and_reads_match_committed_snapshots(tmp_path, history):
    first = len(history)
    barrier = threading.Barrier(6)
    def speak(uid):
        barrier.wait(timeout=5)
        ids = []
        for i in range(4):
            mid = f"{uid}/{i}"
            ids.append(mid)
            storage.append_message(tmp_path, dict(id=mid, type="player", content=mid))
            visible = vis.visible_page(tmp_path, ROOM, 2, 50)
            assert mid in {m["id"] for m in visible["messages"]}
        return ids
    with ThreadPoolExecutor(6) as pool:
        messages = sum(pool.map(speak, range(6)), [])
    stored = storage._read_messages(tmp_path)
    assert stored[:first] == history
    assert sorted(m["id"] for m in stored[first:]) == sorted(messages)
    assert vis.visible_page(tmp_path, ROOM, 2, 50) == reference(stored, 50, None)
