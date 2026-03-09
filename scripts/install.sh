#!/usr/bin/env bash
set -euo pipefail

BOT_USER="proxyctl-bot"
BOT_GROUP="proxyctl-bot"
BOT_LIB_DIR="/usr/local/lib/proxyctl-bot"
BOT_ENV_DIR="/etc/proxyctl-bot"
BOT_ENV_FILE="$BOT_ENV_DIR/bot.env"
BOT_SERVICE_FILE="/etc/systemd/system/proxyctl-bot.service"
SUDOERS_FILE="/etc/sudoers.d/proxyctl-bot"
PROXYCTL_BIN="${PROXYCTL_BOT_PROXYCTL_BIN:-/usr/local/bin/proxyctl}"
BOT_TOKEN="${PROXYCTL_BOT_TOKEN:-}"
ALLOWED_USER_IDS="${PROXYCTL_BOT_ALLOWED_USER_IDS:-}"

if [[ "${EUID}" -ne 0 ]]; then
  echo "run as root: sudo ./scripts/install.sh" >&2
  exit 1
fi

if [[ -z "$BOT_TOKEN" || -z "$ALLOWED_USER_IDS" ]]; then
  echo "PROXYCTL_BOT_TOKEN and PROXYCTL_BOT_ALLOWED_USER_IDS are required" >&2
  exit 1
fi

command -v python3 >/dev/null 2>&1 || { echo "python3 is required" >&2; exit 1; }
[[ -x "$PROXYCTL_BIN" ]] || { echo "proxyctl not found at $PROXYCTL_BIN" >&2; exit 1; }

id -u "$BOT_USER" >/dev/null 2>&1 || adduser --system --group --home /var/lib/proxyctl-bot --shell /usr/sbin/nologin "$BOT_USER"
install -d -m 0755 "$BOT_LIB_DIR" "$BOT_ENV_DIR"
install -m 0755 bot/proxyctl_bot.py "$BOT_LIB_DIR/proxyctl_bot.py"
install -m 0644 systemd/proxyctl-bot.service "$BOT_SERVICE_FILE"

cat > "$BOT_ENV_FILE" <<ENV
PROXYCTL_BOT_TOKEN=$BOT_TOKEN
PROXYCTL_BOT_ALLOWED_USER_IDS=$ALLOWED_USER_IDS
PROXYCTL_BOT_PROXYCTL_BIN=$PROXYCTL_BIN
PROXYCTL_BOT_RUNNER=sudo -n
PROXYCTL_BOT_CMD_TIMEOUT=30
PROXYCTL_BOT_AUDIT_TIMEOUT=90
PROXYCTL_BOT_LOG_LEVEL=INFO
ENV
chmod 600 "$BOT_ENV_FILE"
chown root:root "$BOT_ENV_FILE"

cat > "$SUDOERS_FILE" <<EOF2
Cmnd_Alias PROXYCTL_BOT_CMDS = \\
    $PROXYCTL_BIN service status, \\
    $PROXYCTL_BIN doctor, \\
    $PROXYCTL_BIN user list, \\
    $PROXYCTL_BIN user add * --random --format telegram, \\
    $PROXYCTL_BIN user access * --format generic, \\
    $PROXYCTL_BIN user access * --reset-password --format telegram, \\
    $PROXYCTL_BIN user lock *, \\
    $PROXYCTL_BIN user unlock *, \\
    $PROXYCTL_BIN user delete *, \\
    $PROXYCTL_BIN usage, \\
    $PROXYCTL_BIN usage --user *, \\
    $PROXYCTL_BIN quota list, \\
    $PROXYCTL_BIN quota set * *, \\
    $PROXYCTL_BIN quota del *, \\
    $PROXYCTL_BIN audit

$BOT_USER ALL=(root) NOPASSWD: PROXYCTL_BOT_CMDS
Defaults:$BOT_USER !requiretty
EOF2
chmod 440 "$SUDOERS_FILE"
visudo -cf "$SUDOERS_FILE"
systemctl daemon-reload
systemctl enable --now proxyctl-bot
systemctl --no-pager --full status proxyctl-bot | sed -n '1,25p'
