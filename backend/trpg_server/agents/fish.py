"""Hosted Xiaoyu readiness and in-turn transport failover. Never restart the GPU worker."""
import logging
from threading import Lock, Thread
from time import monotonic
from urllib.parse import urlsplit

import requests

from trpg_server.agents.rate_limit import send_gate, snapshot

logger = logging.getLogger(__name__)
MODEL = "qwen4-35b-a3b-geode-q4i"
ROOT = "http://127.0.0.1:21434/v1"
_lock = Lock()
_last_probe = float("-inf")
_retry_at = 0.0


def is_fish(platform, config):
    section = (config or {}).get("config") or {}
    return (platform == "lmstudio" and section.get("default_model") == MODEL
            and str(section.get("base_url", "")).rstrip("/") in {ROOT, ROOT + "/chat/completions"})


def _probe():
    try:
        # Never start a worker, touch game mode, or send room data during warmup.
        response = requests.get(ROOT + "/models", timeout=(1, 3), allow_redirects=False)
        loaded = any(item.get("id") == MODEL and (item.get("status") or {}).get("value") == "loaded"
                     for item in response.json().get("data", []))
        logger.info("Xiaoyu readiness loaded=%s", loaded)
        if not loaded or any(row["provider"] == "lmstudio" and (row["in_flight"] or row["waiting"])
                             for row in snapshot()):
            return
        # Only when idle. Share the same concurrency gate as real turns.
        with send_gate("lmstudio", max_wait=0.1, label="fish_warmup"):
            check = requests.post(ROOT + "/chat/completions", timeout=(1, 5), allow_redirects=False,
                                  json={"model": MODEL, "stream": False, "max_tokens": 1,
                                        "messages": [{"role": "user", "content": "OK"}]})
            logger.info("Xiaoyu warmup HTTP %s", check.status_code)
    except Exception as exc:
        logger.warning("Xiaoyu readiness unavailable: %s", type(exc).__name__)


def prepare_room():
    global _last_probe
    from trpg_server.routes.chat_helpers import _load_enabled_platform, _load_role_for_content
    try:
        if _load_role_for_content("@KP").get("provider") != "lmstudio":
            return
        if not is_fish(*_load_enabled_platform("lmstudio")):
            return
        with _lock:
            if monotonic() - _last_probe < 600:
                return
            _last_probe = monotonic()
        Thread(target=_probe, daemon=True, name="fish-readiness").start()
    except Exception:
        logger.warning("Xiaoyu readiness skipped")


def backup_target(platforms):
    """Only use an explicitly enabled, keyed DeepSeek chat platform."""
    for name, config in platforms:
        section = config.get("config") or {}
        if not section.get("api_key"):
            continue
        try:
            url = urlsplit(str(section.get("base_url", "")))
        except ValueError:
            continue
        if url.scheme != "https" or url.netloc != "api.deepseek.com":
            continue
        models = [m for m in (config.get("models") or []) if isinstance(m, dict) and m.get("enabled", True)
                  and str(m.get("id", "")).startswith("deepseek-")]
        if models:
            model = next((m for m in models if m["id"] == "deepseek-flash"), models[0])
            return name, {**config, "models": [model]}
    return None


def transport_error(exc):
    text = str(exc).lower()
    return (isinstance(exc, (requests.ConnectionError, requests.Timeout, TimeoutError, ConnectionError))
            or any(t in text for t in ("平台连接失败", "平台请求超时", "illegal memory access",
                                       "out of memory", "refilling a lent slot failed",
                                       "http 5", "http 429", "http 408")))


class FishRequester:
    """Keep the current messages and completed tool results, never replay the turn."""
    def __init__(self, local, backup, switched):
        self.local = local
        self.backup = backup
        self.switched = switched
        self.using_backup = False

    def __call__(self, payload):
        global _retry_at
        if not self.using_backup:
            if not self.backup or monotonic() >= _retry_at:
                try:
                    return self.local(payload)
                except Exception as exc:
                    if not self.backup or not transport_error(exc):
                        raise
                    _retry_at = monotonic() + 30
                    logger.warning("Xiaoyu unavailable, continuing via DeepSeek (%s)", type(exc).__name__)
            self.using_backup = True
            self.switched()
        # Only forward the OpenAI chat fields, not local inference extensions.
        data = {k: v for k, v in payload.items() if k in (
            "messages", "tools", "tool_choice", "temperature", "top_p", "max_tokens", "stop")}
        data.update(model=self.backup["model"], stream=False, thinking={"type": "disabled"})
        return self.backup["agent_requester"](data)
