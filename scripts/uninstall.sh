#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "run as root: sudo ./scripts/uninstall.sh" >&2
  exit 1
fi

systemctl disable --now proxyctl-bot >/dev/null 2>&1 || true
rm -f /etc/systemd/system/proxyctl-bot.service
rm -f /etc/sudoers.d/proxyctl-bot
systemctl daemon-reload
rm -rf /usr/local/lib/proxyctl-bot
rm -rf /etc/proxyctl-bot

echo "removed proxyctl-bot runtime files"
