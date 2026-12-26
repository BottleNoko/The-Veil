"""Beijing Qwen Audio Flash cast and CosyVoice Plus narrator. Credentials stay private."""
import base64
import io
import json
import logging
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
import threading
import wave

import requests
from flask import current_app
from itsdangerous import Signer

from trpg_server.voice import local_cache

MODEL = "cosyvoice-v3.5-plus"
FLASH = "qwen-audio-3.1-tts-flash"
FLASH_VOICE = "longsanshu_v3.1"
FLASH_STYLE = "用普通话，像在深夜给身旁的朋友讲一件亲历的怪事。声音低沉自然，语速稍慢，第一句后停顿，最后一句轻声收住，避免播音腔。"
# Beijing system voices from https://help.aliyun.com/zh/model-studio/qwen-audio-tts-voice-list
# Use fixed styles, never turn a player-supplied name or description into a TTS instruction.
FLASH_ROLES = {
    "npc_male_teen": ("longhuohuo_v3.1", "少年，声音轻快，保留一点青涩"),
    "npc_male_youth": ("anmingyuan_v3.1", "青年男子，嗓音清亮自然"),
    "npc_male_middle": ("longtian_v3.1", "中年男子，语气沉着克制"),
    "npc_male_elder": ("longnan_v3.1", "老年男子，声音略带沙哑，停顿从容"),
    "npc_female_teen": ("anxiaolan_v3.1", "少女，声音清澈，略带青涩"),
    "npc_female_youth": ("longxing_v3.1", "青年女子，语气自然亲切"),
    "npc_female_middle": ("xuyuyuan_v3.1", "中年女子，声音沉稳清晰"),
    "npc_female_elder": ("wenhuaizhi_v3.1", "老年女子，嗓音温厚，停顿从容"),
}
CONFIG = Path.home() / ".config" / "the-veil" / "bailian.json"
PREVIEW = "雨停了。门外的脚步声，却没有停。你屏住呼吸，听见有人在门的另一边，轻轻叫出了你的名字。"
logger = logging.getLogger(__name__)


def valid_voice(voice):
    return re.fullmatch(r"cosyvoice-v3\.5-plus-[a-zA-Z0-9_-]+", voice)


def credentials():
    try:
        if CONFIG.stat().st_mode & 0o077:
            return None
        cfg = json.loads(CONFIG.read_text(encoding="utf8"))
        if not isinstance(cfg, dict):
            return None
        model = cfg.get("model", MODEL)
        valid = ((model == FLASH and cfg["voice"] == FLASH_VOICE)
                 or (model == MODEL and valid_voice(cfg["voice"])))
        if (valid and isinstance(cfg["key"], str) and cfg["key"]
                and re.fullmatch(r"[a-zA-Z0-9-]+", cfg["workspace"])):
            return cfg
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


class BailianError(ValueError):
    """Keep only service error identifiers and parameter names, never raw responses."""

    def __init__(self, status, payload, cfg):
        super().__init__(f"百炼 HTTP {status}")
        self.status = status
        data = payload if isinstance(payload, dict) else {}
        if isinstance(data.get("error"), dict):
            data = data["error"]
        code = str(data.get("code", ""))
        message = str(data.get("message", "")).lower()
        self.code = code if (re.fullmatch(r"[A-Za-z][A-Za-z0-9_.]{0,70}", code)
                             and not any(cfg[k].lower() in code.lower() for k in ("key", "workspace"))) else "Unknown"
        self.fields = [name for name in ("workspace", "api_key", "voice", "speaker", "instruction",
                       "sample_rate", "format", "rate", "model", "quota", "permission", "access",
                       "subscription", "activated", "balance", "url", "region", "text")
                       if re.search(r"\b" + name + r"\b", message)]


def _post(cfg, action, body):
    ws = cfg["workspace"]
    if not re.fullmatch(r"[a-zA-Z0-9-]+", ws):
        raise ValueError("业务空间 ID 格式错误")
    stream = action == "SpeechSynthesizer"
    headers = {"Authorization": "Bearer " + cfg["key"]}
    if stream:
        headers["X-DashScope-SSE"] = "enable"
    response = requests.post(
        f"https://{ws}.cn-beijing.maas.aliyuncs.com/api/v1/services/audio/tts/{action}",
        headers=headers, json=body, stream=stream, timeout=(4, 12), allow_redirects=False,
    )
    if response.status_code != 200:
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        finally:
            response.close()
        raise BailianError(response.status_code, payload, cfg)
    return response


def find_voice(cfg):
    for page in range(10):
        with _post(cfg, "customization", {"model": "voice-enrollment", "input": {
            "action": "list_voice", "page_size": 10, "page_index": page,
        }}) as response:
            voices = response.json()["output"]["voice_list"]
        for item in voices:
            if (valid_voice(item["voice_id"]) and item.get("preview_text") == PREVIEW
                    and "三十五岁左右的男性" in item.get("voice_prompt", "")):
                return item["voice_id"]
        if len(voices) < 10:
            break
    return ""


def _flash_style(profile_id):
    if profile_id == "narrator":
        return FLASH_STYLE
    return f"用普通话扮演{FLASH_ROLES[profile_id][1]}。像在跟眼前的人交谈，情绪随台词自然变化，避免播音腔。"


def supports_profile(model, profile_id):
    return profile_id == "narrator" or (model == FLASH and profile_id in FLASH_ROLES)


def render(cfg, text, speed):
    body = {"model": cfg.get("model", MODEL), "input": {"text": text, "voice": cfg["voice"],
            "format": "pcm", "sample_rate": 24000, "rate": speed}}
    if body["model"] == FLASH:
        body["input"]["instruction"] = _flash_style(cfg.get("profile_id", "narrator"))
    pcm = bytearray()
    start = time.monotonic()
    with _post(cfg, "SpeechSynthesizer", body) as response:
        for line in response.iter_lines():
            if time.monotonic() - start > 25:
                raise TimeoutError
            if not line.startswith(b"data:"):
                continue
            event = json.loads(line[5:])
            if "output" not in event:
                raise BailianError(200, event, cfg)
            output = event["output"]
            chunk = (output.get("audio") or {}).get("data")
            if chunk:
                pcm.extend(base64.b64decode(chunk, validate=True))
            if output.get("finish_reason") == "stop":
                break
        else:
            raise ValueError("未收到音频结束标记")
    if not pcm or len(pcm) % 2:
        raise ValueError("音频无效")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setparams((1, 2, 24000, 0, "NONE", ""))
        wav.writeframes(pcm)
    return buf.getvalue()


# Bound lock count while coalescing concurrent cache misses in this threaded server.
_RENDER_LOCKS = tuple(threading.Lock() for _ in range(64))


def _segment(room_id, text, profile_id):
    # Preserve existing narrator tickets on saved messages. NPC tickets cannot
    # be used to change the role, request a narrator or bill a different room.
    fields = [room_id, text.strip()]
    if profile_id != "narrator":
        fields.extend((FLASH, profile_id))
    return json.dumps(fields, ensure_ascii=False).encode("utf-8")


def _signer():
    return Signer(current_app.secret_key, salt="veil.narration.v1")


def ticket(room_id, text, profile_id="narrator"):
    return _signer().get_signature(_segment(room_id, text, profile_id)).decode("ascii")


def authorized(room_id, text, token, profile_id="narrator"):
    return (isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9_-]{20,100}", token) is not None
            and _signer().verify_signature(_segment(room_id, text, profile_id), token.encode("ascii")))


def _encode(audio):
    # Optional server-only MP3 codec. Single-channel 24 kHz s16 PCM from render().
    import lameenc
    encoder = lameenc.Encoder()
    encoder.set_bit_rate(64)
    encoder.set_in_sample_rate(24000)
    encoder.set_channels(1)
    encoder.set_quality(2)
    return bytes(encoder.encode(audio[44:]) + encoder.flush())


def audio_format():
    return "mp3" if os.environ.get("VEIL_VOICE_MP3") == "1" else "wav"


def synthesize(room_dir, text, speed, settings, *, profile_id="narrator", cache_only=False):
    cfg = credentials()
    if not cfg:
        return None
    start = time.monotonic()
    model = cfg.get("model", MODEL)
    if not supports_profile(model, profile_id):
        return None
    voice = cfg["voice"] if profile_id == "narrator" else FLASH_ROLES[profile_id][0]
    cfg = dict(cfg, voice=voice, profile_id=profile_id)
    cache_text = _flash_style(profile_id) + "\n" + text if model == FLASH else text
    key = local_cache.cache_key(cache_text, voice, speed, engine="cloud", model=model, fmt=audio_format())
    with _RENDER_LOCKS[hash((str(room_dir), key)) % len(_RENDER_LOCKS)]:
        return _render_cached(room_dir, text, speed, settings, cfg, key, start, cache_only)


def _render_cached(room_dir, text, speed, settings, cfg, key, start, cache_only):
    model = cfg.get("model", MODEL)
    voice = cfg["voice"]
    cache = settings.get("cache_enabled")
    try:
        hit = local_cache.lookup(room_dir, key) if cache else None
        if hit:
            audio = Path(hit["path"]).read_bytes()
        elif cache_only:
            return None
        else:
            audio = render(cfg, text, speed)
            duration = (len(audio) - 44) / 48
            if audio_format() == "mp3":
                audio = _encode(audio)
    except Exception as exc:
        logger.warning("Bailian fallback: %s", type(exc).__name__)
        return None
    elapsed = (time.monotonic() - start) * 1000
    if hit:
        duration = hit["entry"].get("audio_ms", 0)
    if cache and not hit:
        try:
            reserve = int(os.environ.get("VEIL_VOICE_RESERVE_MB", "0")) * 1024**2
            if reserve and shutil.disk_usage(room_dir).free < reserve + len(audio):
                logger.warning("Voice storage reserve reached, skipping cache write")
            else:
                local_cache.store(room_dir, key, content=audio, voice_id=voice, model=model,
                                  suffix=audio_format(), latency_ms=elapsed, audio_ms=duration,
                                  text_chars=len(text), settings=settings)
        except Exception as exc:
            logger.warning("Bailian cache: %s", type(exc).__name__)
    return dict(ok=True, audio=audio, format=audio_format(), cache_hit=bool(hit), model=model,
                latency_ms=elapsed, audio_ms=duration)


def configure(site_file, *, model=MODEL, workspace=None, api_key=None):
    from trpg_server.config import update_sections
    import tomllib
    import getpass
    import subprocess
    with site_file.open("rb") as f:
        site = tomllib.load(f)["immersive"]
    allowed = site.get("voice_engine_allowed", "system,local").split(",")
    if "cloud" not in allowed:
        allowed.append("cloud")
    if model not in (MODEL, FLASH):
        raise ValueError("模型不支持")
    print(f"合成雨夜样音验证 {model}，成功后保存密钥并启用私密入口的云端旁白。用量可能计费。")
    cfg = {"workspace": workspace if workspace is not None else input("北京区业务空间 ID > ").strip(),
           "key": api_key if api_key is not None else getpass.getpass("百炼 API Key（不回显）> ").strip()}
    if not cfg["key"]:
        if model == FLASH:
            raise ValueError("缺少密钥")
        return
    if model == FLASH:
        cfg.update(model=FLASH, voice=FLASH_VOICE)
    else:
        try:
            voice = find_voice(cfg)
        except (ValueError, requests.RequestException, KeyError):
            voice = ""
        if not voice:
            voice = input("未能自动匹配，请从百炼音色设计 → 资产复制雨夜音色 ID > ").strip()
        if not valid_voice(voice):
            raise ValueError("需要 CosyVoice 3.5 Plus 音色 ID")
        cfg["voice"] = voice
    audio = render(cfg, PREVIEW, 1.0)
    CONFIG.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=CONFIG.parent, delete=False, mode="w") as tmp:
        json.dump(cfg, tmp)
    os.replace(tmp.name, CONFIG)
    update_sections(site_file, {"immersive": {"voice_engine": "cloud",
                                              "voice_engine_allowed": ",".join(allowed)}})
    print("已验证并保存。首次接入请重启帷幕并刷新网页，在新回合播放旁白。")
    if not Path("/usr/bin/afplay").exists():
        return
    with tempfile.NamedTemporaryFile(suffix=".wav") as sample:
        sample.write(audio)
        sample.flush()
        subprocess.run(["/usr/bin/afplay", sample.name], check=False)
