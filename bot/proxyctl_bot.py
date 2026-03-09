#!/usr/bin/env python3
import json
import logging
import os
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

LOG = logging.getLogger("proxyctl-bot")

HELP_TEXT = """Команды:
/start - открыть меню
/menu - открыть меню
/cancel - отменить текущее действие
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
/summary
/audit
/help
"""

PROMPTS = {
    "add_user": "Отправьте username для нового proxy-пользователя.",
    "quota_set_gb": "Отправьте лимит в ГБ для пользователя {username}. Например: 30",
}

MENU_TEXT = "proxyctl-bot\nВыберите действие."
USERS_TEXT = "Меню пользователей"
USAGE_TEXT = "Меню трафика"
QUOTA_TEXT = "Меню квот"
SUMMARY_TEXT = "Краткая сводка"
CONFIRM_LOCK_TEXT = "Подтвердить блокировку пользователя {username}?"
CONFIRM_RESET_TEXT = "Подтвердить сброс пароля и перевыдачу доступа для {username}?"
CONFIRM_DELETE_TEXT = "Подтвердить удаление пользователя {username}?"
CONFIRM_QUOTA_DEL_TEXT = "Подтвердить удаление квоты для пользователя {username}?"

USER_ACTION_TITLES = {
    "access": "Выберите пользователя для просмотра доступа",
    "access_reset": "Выберите пользователя для сброса доступа",
    "lock": "Выберите пользователя для блокировки",
    "unlock": "Выберите пользователя для разблокировки",
    "usage_user": "Выберите пользователя для просмотра трафика",
    "delete": "Выберите пользователя для удаления",
    "quota_set": "Выберите пользователя для установки квоты",
    "quota_del": "Выберите пользователя для удаления квоты",
}


@dataclass
class Config:
    bot_token: str
    allowed_user_ids: set[int]
    proxyctl_bin: str
    runner_prefix: List[str]
    timeout: int
    audit_timeout: int


@dataclass
class SessionState:
    pending_action: Optional[str] = None
    pending_username: Optional[str] = None


SESSIONS: Dict[int, SessionState] = {}


def main_menu_markup() -> dict:
    return {
        "inline_keyboard": [
            [
                {"text": "Сводка", "callback_data": "menu:summary"},
                {"text": "Doctor", "callback_data": "menu:doctor"},
            ],
            [
                {"text": "Пользователи", "callback_data": "menu:users"},
                {"text": "Трафик", "callback_data": "menu:usage"},
            ],
            [
                {"text": "Квоты", "callback_data": "menu:quota"},
                {"text": "Справка", "callback_data": "menu:help"},
            ],
        ]
    }


def users_menu_markup() -> dict:
    return {
        "inline_keyboard": [
            [
                {"text": "Список", "callback_data": "users:list"},
                {"text": "Добавить", "callback_data": "users:add"},
            ],
            [
                {"text": "Доступ", "callback_data": "users:access"},
                {"text": "Сбросить доступ", "callback_data": "users:access_reset"},
            ],
            [
                {"text": "Заблокировать", "callback_data": "users:lock"},
                {"text": "Разблокировать", "callback_data": "users:unlock"},
            ],
            [
                {"text": "Удалить", "callback_data": "users:delete"},
            ],
            [
                {"text": "Назад", "callback_data": "nav:main"},
            ],
        ]
    }


def usage_menu_markup() -> dict:
    return {
        "inline_keyboard": [
            [
                {"text": "Все пользователи", "callback_data": "usage:all"},
                {"text": "По пользователю", "callback_data": "usage:user"},
            ],
            [
                {"text": "Назад", "callback_data": "nav:main"},
            ],
        ]
    }


def quota_menu_markup() -> dict:
    return {
        "inline_keyboard": [
            [
                {"text": "Список", "callback_data": "quota:list"},
                {"text": "Установить", "callback_data": "quota:set"},
            ],
            [
                {"text": "Удалить", "callback_data": "quota:del"},
                {"text": "Назад", "callback_data": "nav:main"},
            ],
        ]
    }


def confirm_markup(action: str, username: str) -> dict:
    return {
        "inline_keyboard": [
            [
                {"text": "Да", "callback_data": f"confirm:{action}:{username}"},
                {"text": "Нет", "callback_data": "nav:main"},
            ]
        ]
    }


def picker_markup(action: str, users: List[str], back_target: str) -> dict:
    rows = []
    for user in users[:20]:
        rows.append([{"text": user, "callback_data": f"pick:{action}:{user}"}])
    rows.append([{"text": "Назад", "callback_data": back_target}])
    return {"inline_keyboard": rows}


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
    audit_timeout = int(os.environ.get("PROXYCTL_BOT_AUDIT_TIMEOUT", str(max(timeout, 90))))

    return Config(
        bot_token=bot_token,
        allowed_user_ids=allowed_user_ids,
        proxyctl_bin=proxyctl_bin,
        runner_prefix=runner_prefix,
        timeout=timeout,
        audit_timeout=audit_timeout,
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


def send_message(cfg: Config, chat_id: int, text: str, reply_markup: Optional[dict] = None) -> None:
    if len(text) > 3800:
        text = text[:3800] + "\n...truncated..."
    payload = {"chat_id": chat_id, "text": text}
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    api_request(cfg.bot_token, "sendMessage", payload)


def edit_message(cfg: Config, chat_id: int, message_id: int, text: str, reply_markup: Optional[dict] = None) -> None:
    if len(text) > 3800:
        text = text[:3800] + "\n...truncated..."
    payload = {"chat_id": chat_id, "message_id": message_id, "text": text}
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    try:
        api_request(cfg.bot_token, "editMessageText", payload)
    except urllib.error.HTTPError:
        send_message(cfg, chat_id, text, reply_markup=reply_markup)


def answer_callback(cfg: Config, callback_id: str, text: str = "") -> None:
    payload = {"callback_query_id": callback_id}
    if text:
        payload["text"] = text[:180]
    api_request(cfg.bot_token, "answerCallbackQuery", payload)


def sanitize_username(username: str) -> str:
    if not username:
        raise ValueError("username is required")
    allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-")
    if any(ch not in allowed for ch in username):
        raise ValueError("invalid username format")
    return username


def sanitize_quota_gb(value: str) -> str:
    raw = value.strip().replace(",", ".")
    if not raw:
        raise ValueError("quota value is required")
    try:
        gb = float(raw)
    except ValueError as exc:
        raise ValueError("invalid quota value") from exc
    if gb <= 0:
        raise ValueError("quota must be positive")
    return str(int(gb)) if gb.is_integer() else raw


def parse_user_list(raw: str) -> List[Tuple[str, Optional[str]]]:
    users: List[Tuple[str, Optional[str]]] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        name = line.split()[0]
        state = None
        marker = 'passwd_state='
        if marker in line:
            state = line.split(marker, 1)[1].split(')', 1)[0].strip()
        users.append((name, state))
    return users


def get_session(chat_id: int) -> SessionState:
    return SESSIONS.setdefault(chat_id, SessionState())


def clear_session(chat_id: int) -> None:
    SESSIONS.pop(chat_id, None)


def build_command(cfg: Config, argv: List[str]) -> List[str]:
    return cfg.runner_prefix + [cfg.proxyctl_bin] + argv


def run_proxyctl(cfg: Config, argv: List[str]) -> str:
    cmd = build_command(cfg, argv)
    LOG.info("run: %s", shlex.join(cmd))
    timeout = cfg.audit_timeout if argv[:1] == ["audit"] else cfg.timeout
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    output = ((proc.stdout or "") + (proc.stderr or "")).strip()
    if proc.returncode != 0:
        prefix = f"command failed ({proc.returncode})"
        return prefix if not output else f"{prefix}\n{output}"
    return output or "ok"


def get_users(cfg: Config) -> List[Tuple[str, Optional[str]]]:
    return parse_user_list(run_proxyctl(cfg, ["user", "list"]))


def build_summary(cfg: Config) -> str:
    doctor = run_proxyctl(cfg, ["doctor"])
    entries = get_users(cfg)

    service = "unknown"
    port = "unknown"
    udp = "unknown"
    udp_range = "unknown"
    ufw = "unknown"

    for line in doctor.splitlines():
        stripped = line.strip()
        if stripped == "ok: danted is active":
            service = "active"
        elif stripped.startswith("port:"):
            port = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("udp_associate:"):
            udp = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("udp_portrange:"):
            udp_range = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("Status:"):
            ufw = stripped.split(":", 1)[1].strip()

    total = len(entries)
    locked = sum(1 for _name, state in entries if state == "L")
    active_users = total - locked

    lines = [
        SUMMARY_TEXT,
        "",
        f"danted: {service}",
        f"port: {port}",
        f"udp_associate: {udp}",
        f"udp_range: {udp_range}",
        f"ufw: {ufw}",
        f"users_total: {total}",
        f"users_active: {active_users}",
        f"users_locked: {locked}",
    ]
    return "\n".join(lines)


def dispatch_proxyctl(cfg: Config, action: str, value: Optional[str] = None) -> str:
    if action == "status":
        return run_proxyctl(cfg, ["service", "status"])
    if action == "doctor":
        return run_proxyctl(cfg, ["doctor"])
    if action == "summary":
        return build_summary(cfg)
    if action == "list_users":
        return run_proxyctl(cfg, ["user", "list"])
    if action == "quota_list":
        return run_proxyctl(cfg, ["quota", "list"])
    if action == "quota_set":
        if not value or ":" not in value:
            raise ValueError("quota_set requires username:gb")
        username, gb = value.split(":", 1)
        return run_proxyctl(cfg, ["quota", "set", sanitize_username(username), sanitize_quota_gb(gb)])
    if action == "quota_del":
        return run_proxyctl(cfg, ["quota", "del", sanitize_username(value or "")])
    if action == "audit":
        return run_proxyctl(cfg, ["audit"])
    if action == "usage":
        return run_proxyctl(cfg, ["usage"])
    if action == "usage_user":
        return run_proxyctl(cfg, ["usage", "--user", sanitize_username(value or "")])
    if action == "add_user":
        return run_proxyctl(cfg, ["user", "add", sanitize_username(value or ""), "--random", "--format", "telegram"])
    if action == "access":
        user = sanitize_username(value or "")
        out = run_proxyctl(cfg, ["user", "access", user, "--format", "generic"])
        return out + "\n\nСтарый пароль не хранится в открытом виде. Для новой рабочей Telegram-ссылки используйте \"Сбросить доступ\"."
    if action == "access_reset":
        return run_proxyctl(cfg, ["user", "access", sanitize_username(value or ""), "--reset-password", "--format", "telegram"])
    if action == "lock":
        return run_proxyctl(cfg, ["user", "lock", sanitize_username(value or "")])
    if action == "unlock":
        return run_proxyctl(cfg, ["user", "unlock", sanitize_username(value or "")])
    if action == "delete":
        return run_proxyctl(cfg, ["user", "delete", sanitize_username(value or "")])
    raise ValueError(f"unsupported action: {action}")


def handle_text_command(cfg: Config, chat_id: int, text: str) -> Tuple[str, Optional[dict], bool]:
    state = get_session(chat_id)
    if state.pending_action and not text.startswith("/"):
        action = state.pending_action
        if action == "quota_set_gb":
            username = sanitize_username(state.pending_username or "")
            gb = sanitize_quota_gb(text)
            clear_session(chat_id)
            return dispatch_proxyctl(cfg, "quota_set", f"{username}:{gb}"), quota_menu_markup(), False
        clear_session(chat_id)
        username = sanitize_username(text)
        return dispatch_after_user_input(cfg, action, username)

    parts = text.strip().split()
    if not parts:
        return MENU_TEXT, main_menu_markup(), False
    cmd = parts[0].lower()
    args = parts[1:]

    if cmd in {"/start", "/menu"}:
        clear_session(chat_id)
        return MENU_TEXT, main_menu_markup(), False
    if cmd == "/cancel":
        clear_session(chat_id)
        return "Действие отменено.", main_menu_markup(), False
    if cmd == "/help":
        clear_session(chat_id)
        return HELP_TEXT, main_menu_markup(), False
    if cmd == "/status":
        return dispatch_proxyctl(cfg, "status"), main_menu_markup(), False
    if cmd == "/doctor":
        return dispatch_proxyctl(cfg, "doctor"), main_menu_markup(), False
    if cmd == "/summary":
        return dispatch_proxyctl(cfg, "summary"), main_menu_markup(), False
    if cmd == "/list_users":
        return dispatch_proxyctl(cfg, "list_users"), users_menu_markup(), False
    if cmd == "/quota_list":
        return dispatch_proxyctl(cfg, "quota_list"), quota_menu_markup(), False
    if cmd == "/audit":
        return dispatch_proxyctl(cfg, "audit"), main_menu_markup(), False
    if cmd == "/usage":
        if len(args) > 1:
            return "usage: /usage [username]", usage_menu_markup(), False
        if args:
            return dispatch_proxyctl(cfg, "usage_user", args[0]), usage_menu_markup(), False
        return dispatch_proxyctl(cfg, "usage"), usage_menu_markup(), False
    if cmd == "/add_user":
        if len(args) != 1:
            return "usage: /add_user <username>", users_menu_markup(), False
        return dispatch_proxyctl(cfg, "add_user", args[0]), users_menu_markup(), False
    if cmd == "/access":
        if len(args) != 1:
            return "usage: /access <username>", users_menu_markup(), False
        return dispatch_proxyctl(cfg, "access", args[0]), users_menu_markup(), False
    if cmd == "/access_reset":
        if len(args) != 1:
            return "usage: /access_reset <username>", users_menu_markup(), False
        return dispatch_after_user_input(cfg, "access_reset", sanitize_username(args[0]))
    if cmd == "/lock":
        if len(args) != 1:
            return "usage: /lock <username>", users_menu_markup(), False
        return dispatch_after_user_input(cfg, "lock", sanitize_username(args[0]))
    if cmd == "/unlock":
        if len(args) != 1:
            return "usage: /unlock <username>", users_menu_markup(), False
        return dispatch_proxyctl(cfg, "unlock", args[0]), users_menu_markup(), False
    return "Неизвестная команда\n\n" + HELP_TEXT, main_menu_markup(), False


def dispatch_after_user_input(cfg: Config, action: str, username: str) -> Tuple[str, Optional[dict], bool]:
    if action == "lock":
        return CONFIRM_LOCK_TEXT.format(username=username), confirm_markup("lock", username), False
    if action == "access_reset":
        return CONFIRM_RESET_TEXT.format(username=username), confirm_markup("access_reset", username), False
    if action == "delete":
        return CONFIRM_DELETE_TEXT.format(username=username), confirm_markup("delete", username), False
    if action == "quota_del":
        return CONFIRM_QUOTA_DEL_TEXT.format(username=username), confirm_markup("quota_del", username), False
    return dispatch_proxyctl(cfg, action, username), main_menu_markup() if action != "quota_set" else quota_menu_markup(), False


def user_picker_response(cfg: Config, action: str) -> Tuple[str, Optional[dict], bool]:
    entries = get_users(cfg)
    if action == "lock":
        users = [name for name, state in entries if state != "L"]
    elif action == "unlock":
        users = [name for name, state in entries if state == "L"]
    else:
        users = [name for name, _state in entries]
    if not users:
        if action == "lock":
            return "Нет разблокированных пользователей.", users_menu_markup(), True
        if action == "unlock":
            return "Нет заблокированных пользователей.", users_menu_markup(), True
        if action in {"quota_set", "quota_del"}:
            return "Пользователи не найдены.", quota_menu_markup(), True
        return "Пользователи не найдены.", users_menu_markup(), True
    if action == "usage_user":
        back_target = "menu:usage"
    elif action in {"quota_set", "quota_del"}:
        back_target = "menu:quota"
    else:
        back_target = "menu:users"
    return USER_ACTION_TITLES[action], picker_markup(action, users, back_target), True


def handle_callback(cfg: Config, chat_id: int, data: str) -> Tuple[str, Optional[dict], bool]:
    _state = get_session(chat_id)

    if data == "nav:main":
        clear_session(chat_id)
        return MENU_TEXT, main_menu_markup(), True
    if data == "menu:users":
        clear_session(chat_id)
        return USERS_TEXT, users_menu_markup(), True
    if data == "menu:usage":
        clear_session(chat_id)
        return USAGE_TEXT, usage_menu_markup(), True
    if data == "menu:quota":
        clear_session(chat_id)
        return QUOTA_TEXT, quota_menu_markup(), True
    if data == "menu:status":
        clear_session(chat_id)
        return dispatch_proxyctl(cfg, "status"), main_menu_markup(), True
    if data == "menu:doctor":
        clear_session(chat_id)
        return dispatch_proxyctl(cfg, "doctor"), main_menu_markup(), True
    if data == "menu:summary":
        clear_session(chat_id)
        return dispatch_proxyctl(cfg, "summary"), main_menu_markup(), True
    if data == "menu:quota_list":
        clear_session(chat_id)
        return QUOTA_TEXT, quota_menu_markup(), True
    if data == "menu:audit":
        clear_session(chat_id)
        return dispatch_proxyctl(cfg, "audit"), main_menu_markup(), True
    if data == "menu:help":
        clear_session(chat_id)
        return HELP_TEXT, main_menu_markup(), True
    if data == "users:list":
        clear_session(chat_id)
        return dispatch_proxyctl(cfg, "list_users"), users_menu_markup(), True
    if data == "usage:all":
        clear_session(chat_id)
        return dispatch_proxyctl(cfg, "usage"), usage_menu_markup(), True

    if data.startswith("pick:"):
        _, action, username = data.split(":", 2)
        if action == "quota_set":
            state = get_session(chat_id)
            state.pending_action = "quota_set_gb"
            state.pending_username = username
            return PROMPTS["quota_set_gb"].format(username=username), quota_menu_markup(), True
        clear_session(chat_id)
        return dispatch_after_user_input(cfg, action, username)

    if data.startswith("confirm:"):
        clear_session(chat_id)
        _, action, username = data.split(":", 2)
        markup = quota_menu_markup() if action == "quota_del" else main_menu_markup()
        return dispatch_proxyctl(cfg, action, username), markup, True

    if data == "users:add":
        get_session(chat_id).pending_action = "add_user"
        return PROMPTS["add_user"], users_menu_markup(), True
    if data in {"users:access", "users:access_reset", "users:lock", "users:unlock", "users:delete"}:
        action = data.split(":", 1)[1]
        clear_session(chat_id)
        return user_picker_response(cfg, action)
    if data == "usage:user":
        clear_session(chat_id)
        return user_picker_response(cfg, "usage_user")
    if data == "quota:list":
        clear_session(chat_id)
        return dispatch_proxyctl(cfg, "quota_list"), quota_menu_markup(), True
    if data == "quota:set":
        clear_session(chat_id)
        return user_picker_response(cfg, "quota_set")
    if data == "quota:del":
        clear_session(chat_id)
        return user_picker_response(cfg, "quota_del")

    return "Неизвестное действие", main_menu_markup(), True


def extract_message(update: dict) -> Optional[dict]:
    return update.get("message") or update.get("edited_message")


def check_access_message(cfg: Config, message: dict) -> Tuple[bool, str]:
    chat = message.get("chat", {})
    user = message.get("from", {})
    if chat.get("type") != "private":
        return False, "private chat only"
    user_id = user.get("id")
    if user_id not in cfg.allowed_user_ids:
        return False, f"access denied for Telegram user ID {user_id}"
    return True, ""


def check_access_callback(cfg: Config, callback: dict) -> Tuple[bool, str]:
    user_id = (callback.get("from") or {}).get("id")
    if user_id not in cfg.allowed_user_ids:
        return False, f"access denied for Telegram user ID {user_id}"
    message = callback.get("message") or {}
    if (message.get("chat") or {}).get("type") != "private":
        return False, "private chat only"
    return True, ""


def poll_loop(cfg: Config) -> None:
    offset = 0
    while True:
        try:
            data = api_request(
                cfg.bot_token,
                "getUpdates",
                {
                    "timeout": 60,
                    "offset": offset,
                    "allowed_updates": ["message", "edited_message", "callback_query"],
                },
            )
            for item in data.get("result", []):
                offset = max(offset, item["update_id"] + 1)

                callback = item.get("callback_query")
                if callback:
                    ok, reason = check_access_callback(cfg, callback)
                    callback_id = callback["id"]
                    message = callback.get("message") or {}
                    chat_id = (message.get("chat") or {}).get("id")
                    if not ok:
                        LOG.warning("deny callback chat=%s reason=%s", chat_id, reason)
                        try:
                            answer_callback(cfg, callback_id, reason)
                        except urllib.error.URLError:
                            LOG.warning("failed to answer denied callback")
                        if chat_id:
                            send_message(cfg, chat_id, reason)
                        continue
                    try:
                        answer_callback(cfg, callback_id)
                    except urllib.error.URLError:
                        LOG.warning("failed to answer callback promptly")
                    try:
                        text, markup, edit = handle_callback(cfg, chat_id, callback.get("data", ""))
                    except ValueError as exc:
                        text, markup, edit = f"error: {exc}", main_menu_markup(), True
                    except subprocess.TimeoutExpired as exc:
                        timeout_value = int(exc.timeout) if exc.timeout is not None else cfg.timeout
                        text, markup, edit = f"error: proxyctl command timed out after {timeout_value}s", main_menu_markup(), True
                    except Exception as exc:
                        LOG.exception("callback handler error")
                        text, markup, edit = f"error: {exc}", main_menu_markup(), True
                    if chat_id:
                        if edit and message.get("message_id") is not None:
                            edit_message(cfg, chat_id, message["message_id"], text, reply_markup=markup)
                        else:
                            send_message(cfg, chat_id, text, reply_markup=markup)
                    continue

                message = extract_message(item)
                if not message:
                    continue
                ok, reason = check_access_message(cfg, message)
                chat_id = message["chat"]["id"]
                if not ok:
                    LOG.warning("deny chat=%s reason=%s", chat_id, reason)
                    send_message(cfg, chat_id, reason)
                    continue
                text = (message.get("text") or "").strip()
                if not text:
                    continue
                try:
                    reply, markup, _ = handle_text_command(cfg, chat_id, text)
                except ValueError as exc:
                    reply, markup = f"error: {exc}", main_menu_markup()
                except subprocess.TimeoutExpired as exc:
                    timeout_value = int(exc.timeout) if exc.timeout is not None else cfg.timeout
                    reply, markup = f"error: proxyctl command timed out after {timeout_value}s", main_menu_markup()
                except Exception as exc:
                    LOG.exception("handler error")
                    reply, markup = f"error: {exc}", main_menu_markup()
                send_message(cfg, chat_id, reply, reply_markup=markup)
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
