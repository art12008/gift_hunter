from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message, WebAppInfo
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram import F
from aiogram.types import CallbackQuery

router = Router()

def menu(webapp_url=None):
    kb = InlineKeyboardBuilder()
    if webapp_url:
        kb.button(text="🚀 Открыть Gift Hunter", web_app=WebAppInfo(url=webapp_url))
    kb.button(text="🔔 Уведомления", callback_data="toggle")
    kb.button(text="⚙️ Типы событий", callback_data="types")
    kb.button(text="📡 Статус сканера", callback_data="status")
    kb.adjust(1)
    return kb.as_markup()

@router.message(Command("start"))
async def start(message: Message, db):
    await db.add_user(message.chat.id)
    await message.answer(
        "🎁 <b>Gift Hunter</b>\n\n"
        "Отслеживаю публичные NFT-переводы в блокчейне TON. "
        "Уведомления о новых событиях приходят сюда автоматически.\n\n"
        "Важно: адрес TON не позволяет автоматически узнать Telegram username владельца.",
        reply_markup=menu(__import__("os").getenv("WEBAPP_URL", "").strip() or None)
    )

@router.message(Command("status"))
async def status(message: Message, db):
    cursor = await db.get_state("ton_nft_last_lt")
    await message.answer("📡 Сканер запущен.\nКурсор истории: " + ("инициализирован" if cursor else "ожидает инициализации"))

@router.message(Command("pause"))
async def pause(message: Message, db):
    await db.add_user(message.chat.id)
    await db.set_enabled(message.chat.id, False)
    await message.answer("Уведомления выключены. Сканер продолжает собирать события.")

@router.message(Command("resume"))
async def resume(message: Message, db):
    await db.add_user(message.chat.id)
    await db.set_enabled(message.chat.id, True)
    await message.answer("Уведомления снова включены.")

@router.message(Command("types"))
async def types_cmd(message: Message):
    await message.answer(
        "В текущей версии доступны NFT-переводы TON.\n"
        "<code>/settypes all</code> — все найденные переводы\n"
        "<code>/settypes transfer</code> — только переводы NFT"
    )

@router.message(Command("settypes"))
async def settypes(message: Message, db):
    await db.add_user(message.chat.id)
    parts = (message.text or "").split(maxsplit=1)
    value = parts[1].strip() if len(parts) > 1 else "all"
    await db.set_types(message.chat.id, value)
    await message.answer(f"Фильтр сохранён: <code>{value}</code>")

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
    await call.message.answer("Используй /types и /settypes all или список типов через запятую.")

@router.callback_query(F.data == "status")
async def status_callback(call: CallbackQuery, db):
    cursor = await db.get_state("ton_nft_last_lt")
    await call.answer("Сканер активен" if cursor else "Ожидает инициализации")
