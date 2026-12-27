import asyncio
import logging
import os

from dotenv import load_dotenv

load_dotenv()

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
import uvicorn

from app.database import Database
from app.handlers import router
from app.scanner import TelegramGiftScanner, TonNftScanner
from app.webapp import create_app

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)


async def main():
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token or token.startswith("PASTE_"):
        raise RuntimeError("Заполни BOT_TOKEN в переменных окружения хостинга")

    bot = Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher()
    database_path = os.getenv("DATABASE_PATH", "gift_hunter.sqlite3")
    if os.path.dirname(database_path):
        os.makedirs(os.path.dirname(database_path), exist_ok=True)
    db = Database(database_path)
    await db.init()
    dp["db"] = db
    dp.include_router(router)

    collections = [
        value.strip()
        for value in os.getenv("GIFT_COLLECTIONS", "").split(",")
        if value.strip()
    ]
    ton_scanner = TonNftScanner(
        bot=bot,
        db=db,
        poll_seconds=max(15, int(os.getenv("POLL_SECONDS", "30"))),
        collection_addresses=collections,
    )
    gift_scanner = TelegramGiftScanner(
        bot_token=token,
        db=db,
        poll_seconds=max(60, int(os.getenv("TELEGRAM_GIFT_POLL_SECONDS", "120"))),
    )
    ton_task = asyncio.create_task(ton_scanner.run(), name="ton-nft-scanner")
    gifts_task = asyncio.create_task(gift_scanner.run(), name="telegram-gift-scanner")

    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "8000"))
    server = uvicorn.Server(
        uvicorn.Config(create_app(db), host=host, port=port, log_level="info")
    )
    web_task = asyncio.create_task(server.serve(), name="miniapp-web-server")

    try:
        await dp.start_polling(bot)
    finally:
        server.should_exit = True
        for task in (ton_task, gifts_task):
            task.cancel()
        await asyncio.gather(ton_task, gifts_task, web_task, return_exceptions=True)
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
