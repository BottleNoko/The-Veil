"""大房间的短页索引。只记文件版本和字节位置，绝不缓存消息、权限或响应。"""
import json
import os
import shutil
from functools import lru_cache
from pathlib import Path
from threading import Lock

from trpg_server.json_store import atomic_writer

_MIN_BYTES = 128 * 1024
_MAX_BYTES = 256 * 1024
_ROWS = 160


class _Window:
    def __init__(self):
        self.lock = Lock()
        self.offset = None


@lru_cache(maxsize=64)
def _window(path, version):
    return _Window()


def _version(stat):
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def _index(path):
    try:
        stat = path.stat()
    except OSError:
        return None, None
    if stat.st_size < _MIN_BYTES or not stat.st_ino:
        return None, None
    stamp = _version(stat)
    return _window(path.absolute(), (*stamp, stat.st_ctime_ns)), stamp


def _tail(file, expected):
    """只索引本程序的缩进数组。首读须与完整解析逐条一致，特殊旧格式走原路径。"""
    end = file.seek(0, os.SEEK_END)
    start = file.seek(max(0, end - _MAX_BYTES))
    tail = file.read(_MAX_BYTES)
    if not tail.endswith((b"}\n]\n", b"}\r\n]\r\n")):
        return None
    parts = tail.rsplit(b"\n  {", _ROWS)
    if len(parts) < 2:
        return None
    first = len(parts[0]) + 3
    if expected is not None:
        rows = json.loads(b"[" + tail[first:])
        if not isinstance(expected, list) or rows != expected[-len(rows):]:
            return None
    return start + first


def recent(room_dir, reader):
    """返回 (原始行, 是否只读了末尾)。按文件版本合并同一进程内的并发首读。"""
    path = Path(room_dir) / "messages.json"
    window, stamp = _index(path)
    if window is not None:
        with window.lock:
            if window.offset is None:
                rows = reader(room_dir)
                try:
                    with path.open("rb") as file:
                        if isinstance(rows, list) and _version(os.fstat(file.fileno())) == stamp:
                            window.offset = _tail(file, rows)
                except (OSError, ValueError, RecursionError):
                    pass
                return rows, False
        try:
            with path.open("rb") as file:
                if _version(os.fstat(file.fileno())) == stamp:
                    file.seek(window.offset)
                    tail = file.read(_MAX_BYTES + 1)
                    if len(tail) <= _MAX_BYTES:
                        return json.loads(b"[" + tail), True
        except (OSError, ValueError, RecursionError):
            pass
    return reader(room_dir), False


def append_indexed(path, message, reader):
    """调用方持有房间写锁。仅复制已经完整解析过的版本，仍然同步临时文件再原子替换。"""
    window, stamp = _index(path)
    if window is None or not isinstance(message, dict):
        return False
    if window.offset is None:
        # 重启后首次操作可能是直接发言，仍须先校验全量文件。
        recent(path.parent, reader)
        if window.offset is None:
            return False
    # 历史前缀逐字节复制，内存上限与记录总数无关。源文件先关，兼容 Windows。
    with atomic_writer(path, binary=True) as output:
        with path.open("rb") as source:
            if _version(os.fstat(source.fileno())) != stamp:
                raise OSError("房间记录在持锁期间被替换")
            shutil.copyfileobj(source, output, length=_MAX_BYTES)
        if output.tell() != stamp[2]:
            raise OSError("房间记录复制不完整")
        output.seek(-5, os.SEEK_END)
        end = output.read()
        if end.endswith(b"}\n]\n"):
            sep = b"\n"
        elif end == b"\r\n]\r\n":
            sep = b"\r\n"
        else:
            raise ValueError("房间记录末尾不完整")
        output.seek(-1 - 2 * len(sep), os.SEEK_END)
        extra = json.dumps([message], ensure_ascii=False, indent=2)[2:] + "\n"
        output.write(b"," + sep + extra.encode("utf-8").replace(b"\n", sep))
        offset = _tail(output, None)
        identity = _version(os.fstat(output.fileno()))[:3]
    updated, new_stamp = _index(path)
    if updated and new_stamp[:3] == identity:
        updated.offset = offset
    return True
