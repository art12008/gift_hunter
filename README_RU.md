# Gift Hunter Bot + Telegram Mini App

Telegram-бот и Mini App для двух конкретных источников событий: публичные NFT-переводы в TON и изменения списка collectible-подарков у явно добавленных Telegram-пользователей или публичных каналов.

## Что реализовано

- Telegram-бот на aiogram 3 с уведомлениями и командами.
- Telegram Mini App с лентой событий, фильтрами, настройками и watchlist.
- TON Center API v3 без ключа для NFT-переводов. Частота регулируется через \`POLL_SECONDS\`.
- Telegram Bot API \`getUserGifts\` / \`getChatGifts\` для мониторинга отдельных user ID и публичных каналов.
- Сравнение снимков gift-list: новые unique/collectible gifts создают событие и уведомление.
- SQLite с хранимым курсором, историей и снимками watchlist.
- Telegram \`initData\` проверяется на сервере.
- Dockerfile и Railway Blueprint config для развёртывания.

## Важное ограничение по апгрейдам

У Telegram Bot API нет глобальной ленты апгрейдов всех пользователей. \`getUserGifts\` требует числовой \`user_id\`, а \`getChatGifts\` — ID или username канала. Поэтому бот может отслеживать только профили/каналы, добавленные пользователем. На одного пользователя бота действует лимит в 10 целей, чтобы не перегружать бесплатный хостинг.

Для каналов Bot API может возвращать только подарки, сохранённые в профиле канала, если у бота нет права администратора `can_post_messages`. Состав доступных подарков зависит от прав бота в канале.

Если в списке профиля появился новый unique gift, код фиксирует это как \`new collectible\`. Bot API не передаёт в ответе \`getUserGifts\` причину появления: это может быть апгрейд, перевод или покупка. Поэтому приложение не помечает такое событие как гарантированный upgrade.

Блокчейн TON показывает NFT-переводы после появления NFT в сети, но не сам факт нажатия кнопки Upgrade внутри Telegram. Числовой Telegram user ID нельзя заменить на @username в команде \`/watchuser\`.

## Команды бота

- \`/start\` — открыть главное меню.
- \`/watchuser 123456789\` — добавить конкретный Telegram user ID в мониторинг.
- \`/watchchannel @channelname\` — добавить публичный канал.
- \`/watches\` — показать список целей.
- \`/unwatch user:123456789\` — удалить пользователя.
- \`/unwatch chat:@channelname\` — удалить канал.
- \`/pause\` и \`/resume\` — выключить/включить уведомления.
- \`/types\` и \`/settypes all|transfer|unique\` — настроить тип событий.

После добавления цели создаётся первый снимок. Старые unique-подарки не рассылаются задним числом; уведомления приходят при следующих изменениях.

## Локальный запуск

Нужен Python 3.11+.

\`\`\`bash
python -m venv .venv
# macOS/Linux
source .venv/bin/activate
# Windows PowerShell
# .venv\\Scripts\\Activate.ps1
pip install -r requirements.txt
cp .env.example .env
\`\`\`

Заполни \`BOT_TOKEN\` в локальном \`.env\`, затем выполни:

\`\`\`bash
python main.py
\`\`\`

## Переменные окружения

- \`BOT_TOKEN\` — новый токен от @BotFather.
- \`WEBAPP_URL\` — HTTPS URL Mini App.
- \`TON_API_BASE\` — по умолчанию \`https://toncenter.com/api/v3\`.
- \`GIFT_COLLECTIONS\` — необязательные адреса NFT-коллекций через запятую.
- \`POLL_SECONDS\` — интервал TON-сканера, минимум 15 секунд.
- \`TELEGRAM_GIFT_POLL_SECONDS\` — интервал проверки watchlist, минимум 60 секунд.
- \`DATABASE_PATH\` — путь к SQLite. На Railway укажи \`/data/gift_hunter.sqlite3\` и подключи Volume к \`/data\`.
- \`PORT\` — порт HTTP-сервера; Railway задаёт переменную автоматически.

## Развёртывание Railway

1. Подключи GitHub-репозиторий \`art12008/gift_hunter\` к Railway как новый проект/service.
2. Railway обнаружит Dockerfile и соберёт приложение.
3. Создай Volume и смонтируй его в \`/data\`.
4. Добавь переменные \`BOT_TOKEN\` и \`DATABASE_PATH=/data/gift_hunter.sqlite3\`.
5. Сгенерируй публичный домен в Networking. Railway выдаёт HTTPS для \`*.up.railway.app\`.
6. Скопируй домен в \`WEBAPP_URL\` в формате \`https://...\` и перезапусти deploy.
7. В @BotFather настрой Mini App, указав тот же HTTPS URL.

Секреты вводятся в Variables/Secrets хостинга. Не добавляй \`.env\` или токен в GitHub.

## Безопасность

Если токен когда-либо публиковался в чате или репозитории, отзови его через @BotFather и выпусти новый. Не отправляй токен в этот чат.
