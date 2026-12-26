"""Room-scoped, transient previews. Only the completed result enters history."""
import json
import logging
import re
import time
from contextlib import contextmanager
from contextvars import ContextVar

import requests

_sender = ContextVar("kp_stream_sender", default=None)
logger = logging.getLogger(__name__)


@contextmanager
def streaming(preview):
    token = _sender.set(lambda *a, **kw: stream_post(preview, *a, **kw)) if preview else None
    try:
        yield
    finally:
        if token is not None:
            _sender.reset(token)


def sender_options(platform):
    sender = _sender.get()
    return {"post": sender} if sender and platform == "lmstudio" else {}


def stream_post(preview, url, *, headers, json, timeout):
    deadline = time.monotonic() + timeout
    payload = dict(json, stream=True, stream_options={"include_usage": True})
    with requests.post(url, headers=headers, json=payload, timeout=timeout, stream=True) as response:
        if response.status_code in (400, 422) and "stream" in response.text.lower():
            return requests.post(url, headers=headers, json=dict(json, stream=False),
                                 timeout=max(1, deadline - time.monotonic()))
        if not response.ok or "event-stream" not in response.headers.get("Content-Type", ""):
            response.content  # materialize before closing
            return response
        try:
            # A function call can arrive *after* a prose delta. Once a private
            # result has been broadcast, withdrawing the preview is too late.
            private_capable = any(
                (tool.get("function") or {}).get("name") in ("investigator_private_intel", "investigator.private_intel")
                for tool in (json.get("tools") or []) if isinstance(tool, dict))
            data = assemble(response.iter_lines(chunk_size=64), preview, deadline, defer=private_capable)
        except (ValueError, TypeError, AttributeError, requests.RequestException) as exc:
            if isinstance(preview, Preview):
                preview.cancel()
            raise requests.ConnectionError("incomplete KP stream") from exc
        result = requests.Response()
        result.status_code = 200
        result.url = url
        result.headers["Content-Type"] = "application/json"
        result._content = json_bytes(data)
        result._content_consumed = True
        return result


def json_bytes(data):
    return json.dumps(data, ensure_ascii=False).encode("utf-8")


def assemble(lines, preview, deadline, *, defer=False):
    message = {"role": "assistant", "content": ""}
    calls, result = {}, {}
    finish = None
    for line in lines:
        if time.monotonic() > deadline:
            raise requests.Timeout("KP stream deadline")
        if not line.startswith(b"data:"):
            continue
        raw = line[5:].strip()
        if raw == b"[DONE]":
            break
        row = json.loads(raw)
        if row.get("error"):
            raise ValueError("stream error")
        for key in ("model", "id", "usage", "created"):
            if row.get(key) is not None:
                result[key] = row[key]
        for choice in row.get("choices") or []:
            if choice.get("index", 0) != 0:
                continue
            delta = choice.get("delta") or {}
            if delta.get("tool_calls") and message["content"] and isinstance(preview, Preview):
                preview.cancel()
            for part in delta.get("tool_calls") or []:
                call = calls.setdefault(int(part.get("index", 0)), {
                    "type": "function", "id": "", "function": {"name": "", "arguments": ""}})
                if part.get("id"):
                    call["id"] = part["id"]
                for field in ("name", "arguments"):
                    call["function"][field] += (part.get("function") or {}).get(field) or ""
            if delta.get("content"):
                message["content"] += delta["content"]
                if not calls and not defer:
                    preview(message["content"])
            finish = choice.get("finish_reason") or finish
    if not finish or (calls and finish != "tool_calls") or (finish == "tool_calls" and not calls):
        raise ValueError("missing final chunk")
    if calls:
        message["tool_calls"] = [calls[i] for i in sorted(calls)]
    elif defer and finish == "stop" and message["content"]:
        preview(message["content"])
    result["choices"] = [{"message": message, "index": 0, "finish_reason": finish}]
    return result


class Preview:
    def __init__(self, emit, allowed, voice):
        self.emit, self.allowed, self.voice = emit, allowed, voice
        self.sent = ""
        self.disabled = False

    def cancel(self):
        self.disabled = True
        if self.sent:
            try:
                self.emit("", None)
            except Exception:
                logger.debug("Preview cancellation failed", exc_info=True)
            self.sent = ""

    def __call__(self, text):
        if self.disabled or len(text) > 3000:
            return
        end = max(text.rfind(c) for c in "。！？")
        prefix = text[:end + 1].strip()
        if not prefix or prefix == self.sent or not prefix.startswith(self.sent):
            return
        clean = prefix.removeprefix("【旁白】").strip()
        if not clean or re.search(r'[{}<>【】\[\]`#*|：:"“”]|检定|骰|成功|失败|暗投|选项|理智|伤害|[Ss][Aa][Nn]|工具|系统提示|tool_call', clean):
            self.disabled = True
            return
        try:
            if not self.allowed(clean):
                self.cancel()
                return
            audio = self.voice(prefix) if not self.sent else None
            self.emit(clean, audio)
            self.sent = prefix
        except Exception:
            self.disabled = True
            logger.warning("KP preview skipped", exc_info=True)
