# proxyctl-bot

Отдельный Telegram-frontend для `proxyctl` с inline-меню и пошаговыми admin-сценариями.

`proxyctl-bot` — это самостоятельный проект, который дает ограниченный Telegram-интерфейс для уже установленного `proxyctl`. Он не заменяет `proxyctl`, а вызывает фиксированный набор команд через ограниченную политику `sudoers`.

## Что входит в проект

Проект управляет:

- runtime бота
- polling к Telegram Bot API
- ограниченным маппингом на команды `proxyctl`
- `systemd` unit
- примером `sudoers`

Проект не управляет:

- самим Dante
- установкой `proxyctl`
- произвольным shell-доступом
- биллингом и клиентской панелью

## Требования

- Ubuntu 24.04 или похожая systemd-система
- уже установленный `proxyctl`, обычно `/usr/local/bin/proxyctl`
- токен Telegram-бота
- allowlist Telegram user ID

## Модель безопасности

- только private chat
- allowlist по Telegram user ID
- только фиксированный набор команд
- `sudo -n` с явным allowlist команд
- без произвольного shell passthrough

## Интерфейс

Бот поддерживает оба режима:

- классические slash-команды
- интерактивные inline-меню с пошаговыми подсказками
- подтверждение для рискованных действий (`блокировка`, `сброс доступа`)

Разделы главного меню:

- `Сводка`
- Doctor
- `Пользователи`
- `Трафик`
- `Квоты`
- `Справка`

Через кнопки доступны сценарии:

- список пользователей
- добавление пользователя
- выдача данных доступа
- сброс данных доступа
- блокировка
- разблокировка
- удаление пользователя
- список квот
- установка квоты
- удаление квоты

## Поддерживаемые команды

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

## Быстрая установка

```bash
git clone <your-repo-url>
cd proxyctl-bot
sudo PROXYCTL_BOT_TOKEN=<token> \
     PROXYCTL_BOT_ALLOWED_USER_IDS=<telegram_user_id> \
     ./scripts/install.sh
```

## Структура репозитория

```text
bot/proxyctl_bot.py            Основной исполняемый файл бота
bot/proxyctl-bot.env.example   Пример env-конфига
systemd/proxyctl-bot.service   Systemd unit
scripts/install.sh             Установка
scripts/uninstall.sh           Удаление
docs/OPERATIONS.md             Операционная документация
README.ru.md                   Русский README
```

## Примечания

- `proxyctl-bot` специально ограничен по возможностям. Не расширяйте удаленную админку без явной необходимости.
- Если добавляете команды бота, одновременно обновляйте код бота и политику `sudoers`.
