import json
import time

import pytest
import requests
from flask import Flask

from trpg_server.agents import live_turn as live
from trpg_server.routes import chat_helpers as chat
from trpg_server.voice import director, bailian


def packet(delta, reason=None):
    return b'data: ' + json.dumps({"choices": [{"delta": delta, "finish_reason": reason}]}).encode()


def test_private_tool_can_follow_a_complete_sentence_without_preview(monkeypatch):
    response = requests.Response()
    response.status_code = 200
    response.headers["Content-Type"] = "text/event-stream"
    response._content = b"\n".join([
        packet({"content": "只有你看见了那道暗记。"}),
        packet({"tool_calls": [{"index": 0, "id": "a", "function": {
            "name": "investigator_private_intel", "arguments": "{}"}}]}, "tool_calls"),
    ])
    response._content_consumed = True
    monkeypatch.setattr(requests, "post", lambda *a, **kw: response)
    seen = []
    live.stream_post(seen.append, "mock", headers={}, timeout=2, json={
        "tools": [{"type": "function", "function": {"name": "investigator_private_intel"}}]})
    assert not seen


def test_stream_tool_loop_and_accounting():
    seen = []
    rows = [
        packet({"reasoning_content": "hidden"}),
        packet({"tool_calls": [{"index": 0, "id": "a", "function": {"name": "read", "arguments": "{"}}]}),
        packet({"tool_calls": [{"index": 0, "function": {"arguments": "}"}}]}, "tool_calls"),
        b'data: {"usage":{"total_tokens":42},"choices":[]}', b'data: [DONE]']
    data = live.assemble(rows, seen.append, time.monotonic() + 1)
    assert not seen and data["usage"]["total_tokens"] == 42
    assert data["choices"][0]["message"]["tool_calls"][0]["function"] == {"name": "read", "arguments": "{}"}
    with live.streaming(seen.append):
        assert live.sender_options("lmstudio") and not live.sender_options("deepseek")
    assert not live.sender_options("lmstudio")


def test_interrupt_never_commits_partial(monkeypatch):
    response = requests.Response()
    response.status_code = 200
    response.headers['Content-Type'] = 'text/event-stream'
    response._content = packet({"content": "还未结束"})
    response._content_consumed = True
    monkeypatch.setattr(requests, "post", lambda *a, **kw: response)
    with pytest.raises(requests.ConnectionError):
        live.stream_post(lambda text: None, "mock", headers={}, json={}, timeout=1)


def test_only_complete_safe_sentences():
    seen = []
    def new():
        return live.Preview(lambda text, voice: seen.append((text, voice)), lambda t: "秘密" not in t, lambda t: 1)
    for text in ('{"reply":"雨。"}', "掷骰成功。", "秘密。", "【NPC：林】你好。", "雨还没停"):
        new()(text)
    assert not seen
    preview = new()
    for text in ("【旁白】雨停了。风", "【旁白】雨停了。风起", "【旁白】雨停了。风起了。"):
        preview(text)
    assert seen == [("雨停了。", 1), ("雨停了。风起了。", None)]


def test_rolling_memory_preserves_recent_and_pinned():
    history = [{"role": role, "content": str(i)} for i in range(8) for role in ("user", "assistant")]
    assert chat._rolling_due(history) and not chat._rolling_due(history[:-1])
    def request(payload):
        return {"choices": [{"message": {"content": json.dumps({"narrative": "旧钟停了",
                "key_facts": [{"type": "npc_status", "text": "守夜人信任小林"}]})}}]}
    result = chat._compact_history_with_ai(request, "mock", history, keep_recent=4)
    assert result[1:] == history[-4:] and not chat._rolling_due(result)
    recent = result + [{"role": "assistant", "content": "雨" * 200}]
    prompt = chat._history_for_request(recent, max_chars=100)
    assert "守夜人信任小林" in prompt[0]["content"]
    assert sum(len(item["content"]) for item in prompt) <= 100
    assert len(recent[-1]["content"]) == 200


def test_first_sentence_quota_and_ticket(tmp_path, monkeypatch):
    settings = dict(enabled=True, engine="cloud", autoplay=True, room_hourly_cap=1,
                    max_segment_chars=60, max_turn_chars=800, max_segments=24)
    monkeypatch.setattr(director, "load_voice_settings", lambda _: settings)
    monkeypatch.setattr(director, "resolve_room_voice", lambda *a: settings)
    monkeypatch.setattr(director.voice_engine, "engine_health", lambda _: {"ok": True})
    monkeypatch.setattr(bailian, "credentials", lambda: {})
    app = Flask(__name__)
    app.secret_key = "mock"
    with app.app_context():
        args = dict(room_dir=tmp_path, room_id="a", message_id="b", live={})
        first = director.prepare_voice("【旁白】雨停了。", preview=True, **args)["voice"]
        full = director.prepare_voice("【旁白】雨停了。风起了。", **args)
        assert first["segments"][0]["narration_ticket"] == full["voice"]["segments"][0]["narration_ticket"]
        assert [s["text"] for s in full["voice"]["segments"]] == ["雨停了。", "风起了。"]
        assert full["content"] == "雨停了。风起了。"
        assert director.load_room_voice(tmp_path)["usage"]["count"] == 1
