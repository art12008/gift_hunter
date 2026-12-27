import os

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message, WebAppInfo
from aiogram.utils.keyboard import InlineKeyboardBuilder

router = Router()


def menu(webapp_url=None):
    keyboard = InlineKeyboardBuilder()
    if webapp_url:
        keyboard.button(
            text="🚀 Открыть Gift Hunter",
            web_app=WebAppInfo(url=webapp_url),
        )
    keyboard.button(text="🔔 Уведомления", callback_data="toggle")
    keyboard.button(text="⚙️ Типы событий", callback_data="types")
    keyboard.button(text="📡 Статус сканера", callback_data="status")
    keyboard.adjust(1)
    return keyboard.as_markup()


@router.message(Command("start"))
async def start(message: Message, db):
    await db.add_user(message.chat.id)
    await message.answer(
        "🎁 <b>Gift Hunter</b>\n\n"
        "Мониторинг публичных NFT-переводов TON и новых collectible-подарков "
        "в выбранных Telegram-профилях и каналах.\n\n"
        "Добавить профиль: <code>/watchuser 123456789</code>\n"
        "Добавить канал: <code>/watchchannel @channel</code>\n"
        "Список целей: <code>/watches</code>",
        reply_markup=menu(os.getenv("WEBAPP_URL", "").strip() or None),
    )


@router.message(Command("status"))
async def status(message: Message, db):
    cursor = await db.get_state("ton_nft_last_lt:all")
    await message.answer(
        "📡 Сканер запущен.\n"
        + (f"Курсор TON: <code>{cursor}</code>" if cursor else "Курсор TON пока инициализируется.")
    )


@router.message(Command("pause"))
async def pause(message: Message, db):
    await db.add_user(message.chat.id)
    await db.set_enabled(message.chat.id, False)
    await message.answer("Уведомления выключены. Сбор событий продолжается.")


@router.message(Command("resume"))
async def resume(message: Message, db):
    await db.add_user(message.chat.id)
    await db.set_enabled(message.chat.id, True)
    await message.answer("Уведомления снова включены.")


@router.message(Command("types"))
async def types_cmd(message: Message):
    await message.answer(
        "Доступные фильтры: <code>all</code>, <code>transfer</code>, "
        "<code>unique</code>.\n"
        "Пример: <code>/settypes unique</code>"
    )


@router.message(Command("settypes"))
async def settypes(message: Message, db):
    await db.add_user(message.chat.id)
    parts = (message.text or "").split(maxsplit=1)
    value = parts[1].strip().lower() if len(parts) > 1 else "all"
    allowed = {"all", "transfer", "unique"}
    if value not in allowed:
        await message.answer("Используй: <code>all</code>, <code>transfer</code> или <code>unique</code>.")
        return
    await db.set_types(message.chat.id, value)
    await message.answer(f"Фильтр сохранён: <code>{value}</code>")


@router.message(Command("watchuser"))
async def watch_user(message: Message, db):
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) != 2 or not parts[1].isdigit():
        await message.answer("Формат: <code>/watchuser 123456789</code>. Нужен числовой Telegram user ID, не username.")
        return
    value = parts[1]
    await db.add_user(message.chat.id)
    added = await db.add_watch(message.chat.id, "user", value)
    if added is None:
        await message.answer("Можно отслеживать не более 10 целей. Удали одну через /unwatch, чтобы добавить другую.")
        return
    await message.answer(
        f"Добавил профиль <code>{value}</code>. Первый снимок списка подарков создаётся сейчас; уведомления начнутся при следующих изменениях."
    )


@router.message(Command("watchchannel"))
async def watch_channel(message: Message, db):
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) != 2 or not parts[1].startswith("@"):
        await message.answer("Формат: <code>/watchchannel @channelname</code>.")
        return
    value = parts[1]
    await db.add_user(message.chat.id)
    added = await db.add_watch(message.chat.id, "chat", value)
    if added is None:
        await message.answer("Можно отслеживать не более 10 целей. Удали одну через /unwatch, чтобы добавить другую.")
        return
    await message.answer(
        f"Добавил канал {value}. Первый снимок списка подарков создаётся сейчас."
    )


@router.message(Command("unwatch"))
async def unwatch(message: Message, db):
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) != 2:
        await message.answer("Формат: <code>/unwatch user:123456789</code> или <code>/unwatch chat:@channel</code>.")
        return
    target = parts[1].strip()
    if ":" not in target:
        await message.answer("Укажи цель как <code>user:123456789</code> или <code>chat:@channel</code>.")
        return
    target_type, value = target.split(":", 1)
    if target_type not in {"user", "chat"}:
        await message.answer("Тип должен быть user или chat.")
        return
    removed = await db.remove_watch(message.chat.id, target_type, value)
    await message.answer("Наблюдение удалено." if removed else "Такой цели нет в списке.")


@router.message(Command("watches"))
async def watches(message: Message, db):
    rows = await db.get_watches_for_chat(message.chat.id)
    if not rows:
        await message.answer("Список пуст. Добавь профиль через /watchuser или канал через /watchchannel.")
        return
    lines = ["<b>Отслеживаемые цели:</b>"]
    for row in rows:
        lines.append(f"• <code>{row['target_type']}:{row['target_value']}</code>")
    lines.append("Удаление: <code>/unwatch user:123456789</code>")
    await message.answer("\n".join(lines))


@router.callback_query(F.data == "toggle")
async def toggle(call: CallbackQuery, db):
    await db.add_user(call.message.chat.id)
    current = await db.get_user(call.message.chat.id)
    enabled = not current["enabled"]
    await db.set_enabled(call.message.chat.id, enabled)
    await call.answer("Настройка обновлена")
    await call.message.answer("Уведомления включены." if enabled else "Уведомления выключены.")


@router.callback_query(F.data == "types")
async def types_callback(call: CallbackQuery):
    await call.answer()
    await call.message.answer("Используй /types и /settypes all, transfer или unique.")


@router.callback_query(F.data == "status")
async def status_callback(call: CallbackQuery, db):
    cursor = await db.get_state("ton_nft_last_lt:all")
    await call.answer("Сканер активен" if cursor else "Курсор инициализируется")
