# Gift Hunter Bot + Telegram Mini App

Telegram-бот и Mini App для наблюдения за переводами коллекционных Telegram-подарков в TON и изменениями collectible-подарков у явно добавленных Telegram-пользователей или публичных каналов.

## Что реализовано

- Бот на aiogram 3 с уведомлениями и командами.
- Telegram Mini App: лента событий, фильтры, настройки и watchlist.
- Выбор всех известных коллекций Telegram Gifts или только отмеченных коллекций. Выбор сохраняется отдельно для каждого пользователя и влияет на сканирование и уведомления.
- TON Center API v3 без ключа для переводов известных коллекций Telegram Gifts. Если `GIFT_COLLECTIONS` не задан, используется встроенный список коллекций; обычные TON NFT не попадают в ленту.
- Telegram Bot API `getUserGifts` / `getChatGifts` для целей, добавленных вручную.
- SQLite: состояние сканеров, история событий и снимки watchlist.
- Проверка подписи Telegram `initData` на сервере.
- Dockerfile, Railway config и health-check `/healthz`.

## Ограничения

Глобальной ленты апгрейдов всех пользователей Telegram нет. Бот может отслеживать только указанные пользователем цели: личный профиль по числовому Telegram user ID или публичный канал по `@username`.

Перевод в TON содержит адрес кошелька, а не имя человека или его обычный Telegram username. Бот пытается найти связанную публичную запись TON DNS (`.t.me` или `.ton`). Если найден `.t.me`, в уведомлении будет ссылка на соответствующий Telegram username. Если такой записи нет, будет показано «Публичный профиль не найден» и ссылка на кошелёк в Tonviewer. Это не гарантирует, что найденный username принадлежит именно владельцу кошелька.

Новый unique-подарок в списке профиля помечается как `new collectible`. Bot API не указывает в `getUserGifts`, появился ли он из-за апгрейда, перевода или покупки. Само нажатие кнопки Upgrade не видно в TON-блокчейне.

Для публичных каналов `getChatGifts` может возвращать только подарки, сохранённые в профиле канала, если у бота нет права `can_post_messages`. На один аккаунт разрешено не более 10 отслеживаемых целей.

TON Center API v3 без ключа ограничен примерно 1 запросом в секунду. Сканер делает паузу между запросами и использует интервал не менее 15 секунд.

## Команды бота

- `/start` — главное меню и кнопка открытия Mini App.
- `/watchuser 123456789` — добавить профиль по числовому Telegram ID.
- `/watchchannel @channelname` — добавить публичный канал.
- `/watches` — показать цели.
- `/unwatch user:123456789` или `/unwatch chat:@channelname` — удалить цель.
- `/pause` и `/resume` — отключить или включить уведомления.
- `/types` и `/settypes all|transfer|unique` — настроить фильтр.

## Локальный запуск

Требуется Python 3.11+.

```bash
python -m venv .venv
# macOS/Linux
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python main.py
```

Для Windows PowerShell команда активации окружения: `.venv\Scripts\Activate.ps1`.

Заполни `BOT_TOKEN` в локальном `.env`. Не публикуй этот файл.

## Переменные окружения

- `BOT_TOKEN` — новый секретный токен от @BotFather.
- `WEBAPP_URL` — полный HTTPS URL Mini App.
- `TON_API_BASE` — по умолчанию `https://toncenter.com/api/v3`.
- `GIFT_COLLECTIONS` — необязательный список адресов коллекций через запятую. Если пусто, используется встроенный список Telegram Gift collections. Если задан, сканируются только указанные адреса.
- `POLL_SECONDS` — интервал TON-сканера, минимум 15 секунд.
- `TELEGRAM_GIFT_POLL_SECONDS` — интервал Telegram Gift scanner, минимум 60 секунд.
- `DATABASE_PATH` — путь к SQLite; на Railway используй `/data/gift_hunter.sqlite3` и подключи Volume к `/data`.
- `PORT` — HTTP-порт, задаётся хостингом.

## Развёртывание Railway

1. Подключи репозиторий `art12008/gift_hunter` к Railway как новый service.
2. Создай Volume и смонтируй его в `/data`.
3. Добавь переменную `DATABASE_PATH=/data/gift_hunter.sqlite3`.
4. Сделай первый deploy. Если `BOT_TOKEN` отсутствует, запустится только веб-сервер и health-check.
5. В Networking нажми Generate Domain. Railway выдаёт домен `*.up.railway.app` с HTTPS.
6. В Variables добавь `BOT_TOKEN` и `WEBAPP_URL=https://твой-домен.up.railway.app`, затем перезапусти deploy.
7. В @BotFather укажи тот же HTTPS URL как адрес Mini App.

Бесплатный тариф Railway включает $5 ежемесячного лимита использования; когда лимит исчерпан, сервисы останавливаются до следующего расчётного периода. Постоянная работа бота расходует этот лимит.

## Безопасность

Не добавляй `.env`, токен бота или другие секреты в GitHub. Если токен когда-либо публиковался, отзови его через @BotFather и выпусти новый. Вводи секрет только в Variables/Secrets хостинга.