"""Private Flash setup. Never log raw input, HTTP bodies, URLs or exception text."""
from getpass import getpass
import os
import tempfile
import json
from pathlib import Path
import re
import requests
from trpg_server.voice import bailian

STATUS = bailian.CONFIG.with_name("flash-setup.status")


def report(code, message):
    STATUS.write_text(code + "\n", encoding="utf8")
    print(message, flush=True)


PENDING = STATUS.with_name("flash-pending.json")


def remember(workspace, key):
    with tempfile.NamedTemporaryFile(dir=STATUS.parent, mode="w", delete=False) as tmp:
        json.dump({"workspace":workspace, "key":key}, tmp)
    os.replace(tmp.name, PENDING)


def run():
    os.umask(0o077)
    PENDING.unlink(missing_ok=True)
    report("started", "请输入北京区业务空间 ID 和 API Key。两项均隐藏输入，粘贴后按回车。")
    workspace = getpass("业务空间 ID（不是空间名称或账号 ID）> ").strip()
    if not re.fullmatch(r"[a-zA-Z0-9-]{1,63}", workspace) or workspace.lower().startswith("sk-"):
        report("invalid_workspace", "业务空间 ID 格式错误，请在百炼业务空间详情中复制 ID。")
        return False
    key = getpass("百炼 API Key > ").strip()
    if not key or not key.isascii() or any(c.isspace() for c in key):
        report("invalid_key", "密钥为空或格式异常，请重新复制。")
        return False
    if input("若验证失败，是否在服务器私有目录暂存这组配置供排查？[y/N] ").strip().lower() in ("y", "yes"):
        remember(workspace, key)
    return verify(workspace, key)


def verify(workspace, key):
    report("testing", "正在验证千问 3.1 Flash，合成一段雨夜台词。")
    try:
        bailian.configure(Path("data/config/general.toml"), model=bailian.FLASH,
                          workspace=workspace, api_key=key)
        cfg = bailian.credentials()
        if not cfg or cfg.get("model") != bailian.FLASH:
            report("not_saved", "配置回读失败。")
            return False
    except Exception as exc:
        if re.fullmatch(r"百炼 HTTP [0-9]{3}", str(exc)):
            status = str(exc)[-3:]
            msg = {"400":"请检查模型参数和业务空间。", "401":"请检查密钥是否有效，是否属于该北京区空间。",
                   "403":"请检查模型开通状态及密钥授权。", "404":"请核对北京区业务空间 ID。",
                   "429":"请检查可用额度和限流。", "402":"请检查账户余额或额度。"}.get(status,"请核对百炼服务状态。")
            detail = ""
            if isinstance(exc, bailian.BailianError):
                detail = " " + exc.code + " " + ",".join(exc.fields)
            report("http_"+status+detail, f"百炼 HTTP {status}{detail}，{msg}")
        elif isinstance(exc,(requests.Timeout,TimeoutError)):
            report("timeout", "百炼合成超时。")
        elif isinstance(exc,requests.ConnectionError):
            report("connection_error", "无法连接百炼，请核对业务空间 ID 和网络。")
        else:
            report(type(exc).__name__, "配置未完成，错误类型 "+type(exc).__name__)
        return False
    PENDING.unlink(missing_ok=True)
    report("verified", "已确认密钥和音频有效，正在重启。")
    return True


if __name__ == "__main__":
    try:
        raise SystemExit(0 if run() else 1)
    except (EOFError, KeyboardInterrupt):
        report("cancelled", "配置已取消。")
        raise SystemExit(1)
