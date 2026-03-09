# proxyctl-bot

Telegram bot frontend for `proxyctl` with inline menus and guided admin flows.

`proxyctl-bot` is a standalone project that provides a constrained Telegram interface for an existing `proxyctl` installation. It does not replace `proxyctl`; it calls a fixed set of `proxyctl` commands through a restricted `sudoers` policy.

## Scope

This project manages:

- bot runtime
- Telegram polling loop
- constrained mapping to `proxyctl` commands
- `systemd` unit
- example `sudoers` policy

This project does not manage:

- Dante itself
- `proxyctl` installation
- arbitrary shell execution
- billing or customer panel logic

## Requirements

- Ubuntu 24.04 or similar systemd-based distro
- existing `proxyctl` installation, typically at `/usr/local/bin/proxyctl`
- Telegram bot token
- Telegram user ID allowlist

## Security model

- private chat only
- allowlist by Telegram user ID
- fixed command surface only
- `sudo -n` with explicit command allowlist
- no arbitrary shell passthrough

## Interface

The bot supports both:

- classic slash commands
- interactive inline menus with guided prompts

Main menu sections:

- `Сводка`
- Doctor
- `Пользователи`
- `Трафик`
- `Квоты`
- `Справка`

User workflows available from buttons:

- list users
- add user
- show access
- reset access
- lock user
- unlock user
- delete user
- quota list
- quota set
- quota delete

## Supported commands

```text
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
```

## Quick install

```bash
git clone <your-repo-url>
cd proxyctl-bot
sudo PROXYCTL_BOT_TOKEN=<token> \
     PROXYCTL_BOT_ALLOWED_USER_IDS=<telegram_user_id> \
     ./scripts/install.sh
```

## Repository layout

```text
bot/proxyctl_bot.py            Main bot executable
bot/proxyctl-bot.env.example   Example env file
systemd/proxyctl-bot.service   Systemd unit
scripts/install.sh             Install helper
scripts/uninstall.sh           Uninstall helper
docs/OPERATIONS.md             Operations guide
README.ru.md                   Russian README
```

## Notes

- `proxyctl-bot` is intentionally narrow. Keep remote admin scope small.
- If you add bot commands, update both the bot code and the sudoers policy together.
