# Operations

## Status

```bash
sudo systemctl status proxyctl-bot --no-pager
```

## Logs

```bash
sudo journalctl -u proxyctl-bot -f --no-pager
```

## Restart

```bash
sudo systemctl restart proxyctl-bot
```

## Config

```bash
sudo sed -n '1,120p' /etc/proxyctl-bot/bot.env
sudo visudo -cf /etc/sudoers.d/proxyctl-bot
```

## Uninstall

```bash
sudo ./scripts/uninstall.sh
```
