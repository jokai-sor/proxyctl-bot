#!/usr/bin/env python3
import json
import logging
import os
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

LOG = logging.getLogger("proxyctl-bot")

HELP_TEXT = """Available commands:
/status
/doctor
/list_users
/add_user <username>
/access <username>
/access_reset <username>
/lock <username>
/unlock <username>
/usage [username]
/quota_list
/audit
/help
"""


@dataclass
class Config:
    bot_token: str
    allowed_user_ids: set[int]
    proxyctl_bin: str
    runner_prefix: List[str]
    timeout: int


def load_config() -> Config:
    bot_token = os.environ.get("PROXYCTL_BOT_TOKEN", "").strip()
    if not bot_token:
        raise SystemExit("PROXYCTL_BOT_TOKEN is required")

    allowed_raw = os.environ.get("PROXYCTL_BOT_ALLOWED_USER_IDS", "").strip()
    if not allowed_raw:
        raise SystemExit("PROXYCTL_BOT_ALLOWED_USER_IDS is required")
    try:
        allowed_user_ids = {int(x.strip()) for x in allowed_raw.split(",") if x.strip()}
    except ValueError as exc:
        raise SystemExit(f"invalid PROXYCTL_BOT_ALLOWED_USER_IDS: {exc}")
    if not allowed_user_ids:
        raise SystemExit("no allowed Telegram user IDs configured")

    proxyctl_bin = os.environ.get("PROXYCTL_BOT_PROXYCTL_BIN", "/usr/local/bin/proxyctl").strip()
    runner_raw = os.environ.get("PROXYCTL_BOT_RUNNER", "sudo -n").strip()
    runner_prefix = shlex.split(runner_raw) if runner_raw else []
    timeout = int(os.environ.get("PROXYCTL_BOT_CMD_TIMEOUT", "30"))

    return Config(
        bot_token=bot_token,
        allowed_user_ids=allowed_user_ids,
        proxyctl_bin=proxyctl_bin,
        runner_prefix=runner_prefix,
        timeout=timeout,
    )


def api_request(token: str, method: str, payload: dict) -> dict:
    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=70) as resp:
        return json.loads(resp.read().decode())


def send_message(cfg: Config, chat_id: int, text: str) -> None:
    if len(text) > 3800:
        text = text[:3800] + "\n...truncated..."
    api_request(cfg.bot_token, "sendMessage", {"chat_id": chat_id, "text": text})


def sanitize_username(username: str) -> str:
    if not username:
        raise ValueError("username is required")
    allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-")
    if any(ch not in allowed for ch in username):
        raise ValueError("invalid username format")
    return username


def build_command(cfg: Config, argv: List[str]) -> List[str]:
    return cfg.runner_prefix + [cfg.proxyctl_bin] + argv


def run_proxyctl(cfg: Config, argv: List[str]) -> str:
    cmd = build_command(cfg, argv)
    LOG.info("run: %s", shlex.join(cmd))
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=cfg.timeout,
        check=False,
    )
    output = (proc.stdout or "") + (proc.stderr or "")
    output = output.strip()
    if proc.returncode != 0:
        prefix = f"command failed ({proc.returncode})"
        return prefix if not output else f"{prefix}\n{output}"
    return output or "ok"


def handle_command(cfg: Config, text: str) -> str:
    parts = text.strip().split()
    if not parts:
        return HELP_TEXT
    cmd = parts[0].lower()
    args = parts[1:]

    if cmd in {"/start", "/help"}:
        return HELP_TEXT
    if cmd == "/status":
        return run_proxyctl(cfg, ["service", "status"])
    if cmd == "/doctor":
        return run_proxyctl(cfg, ["doctor"])
    if cmd == "/list_users":
        return run_proxyctl(cfg, ["user", "list"])
    if cmd == "/add_user":
        if len(args) != 1:
            return "usage: /add_user <username>"
        user = sanitize_username(args[0])
        return run_proxyctl(cfg, ["user", "add", user, "--random", "--format", "telegram"])
    if cmd == "/access":
        if len(args) != 1:
            return "usage: /access <username>"
        user = sanitize_username(args[0])
        return run_proxyctl(cfg, ["user", "access", user, "--format", "telegram"])
    if cmd == "/access_reset":
        if len(args) != 1:
            return "usage: /access_reset <username>"
        user = sanitize_username(args[0])
        return run_proxyctl(cfg, ["user", "access", user, "--reset-password", "--format", "telegram"])
    if cmd == "/lock":
        if len(args) != 1:
            return "usage: /lock <username>"
        user = sanitize_username(args[0])
        return run_proxyctl(cfg, ["user", "lock", user])
    if cmd == "/unlock":
        if len(args) != 1:
            return "usage: /unlock <username>"
        user = sanitize_username(args[0])
        return run_proxyctl(cfg, ["user", "unlock", user])
    if cmd == "/usage":
        if len(args) > 1:
            return "usage: /usage [username]"
        if args:
            user = sanitize_username(args[0])
            return run_proxyctl(cfg, ["usage", "--user", user])
        return run_proxyctl(cfg, ["usage"])
    if cmd == "/quota_list":
        return run_proxyctl(cfg, ["quota", "list"])
    if cmd == "/audit":
        return run_proxyctl(cfg, ["audit"])
    return "unknown command\n\n" + HELP_TEXT


def extract_message(update: dict) -> Optional[dict]:
    return update.get("message") or update.get("edited_message")


def check_access(cfg: Config, message: dict) -> tuple[bool, str]:
    chat = message.get("chat", {})
    user = message.get("from", {})
    chat_type = chat.get("type")
    user_id = user.get("id")
    if chat_type != "private":
        return False, "private chat only"
    if user_id not in cfg.allowed_user_ids:
        return False, f"access denied for Telegram user ID {user_id}"
    return True, ""


def poll_loop(cfg: Config) -> None:
    offset = 0
    while True:
        try:
            data = api_request(
                cfg.bot_token,
                "getUpdates",
                {"timeout": 60, "offset": offset, "allowed_updates": ["message", "edited_message"]},
            )
            for item in data.get("result", []):
                offset = max(offset, item["update_id"] + 1)
                message = extract_message(item)
                if not message:
                    continue
                ok, reason = check_access(cfg, message)
                chat_id = message["chat"]["id"]
                if not ok:
                    LOG.warning("deny chat=%s reason=%s", chat_id, reason)
                    send_message(cfg, chat_id, reason)
                    continue
                text = (message.get("text") or "").strip()
                if not text:
                    continue
                try:
                    reply = handle_command(cfg, text)
                except ValueError as exc:
                    reply = f"error: {exc}"
                except subprocess.TimeoutExpired:
                    reply = f"error: proxyctl command timed out after {cfg.timeout}s"
                except Exception as exc:  # pragma: no cover - operational fallback
                    LOG.exception("handler error")
                    reply = f"error: {exc}"
                send_message(cfg, chat_id, reply)
        except urllib.error.URLError as exc:
            LOG.warning("telegram api error: %s", exc)
            time.sleep(5)
        except Exception:
            LOG.exception("poll loop error")
            time.sleep(5)


def main() -> int:
    logging.basicConfig(
        level=os.environ.get("PROXYCTL_BOT_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(message)s",
    )
    cfg = load_config()
    if not Path(cfg.proxyctl_bin).exists():
        raise SystemExit(f"proxyctl binary not found: {cfg.proxyctl_bin}")
    LOG.info("starting proxyctl bot")
    poll_loop(cfg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
