# Operations

## Telegram UX

Primary flow:

1. Send `/start` or `/menu`
2. Use inline buttons
3. Для действий с пользователем бот показывает picker или запрашивает только недостающий ввод
4. Для рискованных действий бот просит подтверждение кнопками
5. Используйте `/cancel` для сброса текущего сценария

Main menu:

- `Сводка`
- `Doctor`
- `Пользователи`
- `Трафик`
- `Квоты`
- `Справка`

Quota flow:

1. `Квоты -> Список` показывает текущие квоты
2. `Квоты -> Установить` открывает список пользователей, затем бот просит лимит в ГБ
3. `Квоты -> Удалить` открывает список пользователей и просит подтверждение

Fallback flow:

- all supported slash commands still work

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
