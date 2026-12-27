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
from app.scanner import GiftScanner
from app.webapp import create_app

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)


async def main():
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token or token.startswith("PASTE_"):
        raise RuntimeError("Заполни BOT_TOKEN в локальном .env или секретах хостинга")

    bot = Bot(
        token=token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()
    db = Database(os.getenv("DATABASE_PATH", "gift_hunter.sqlite3"))
    await db.init()
    dp["db"] = db
    dp.include_router(router)

    collections = [
        value.strip()
        for value in os.getenv("GIFT_COLLECTIONS", "").split(",")
        if value.strip()
    ]
    scanner = GiftScanner(
        bot=bot,
        db=db,
        poll_seconds=max(15, int(os.getenv("POLL_SECONDS", "15"))),
        collection_addresses=collections,
    )
    scan_task = asyncio.create_task(scanner.run())

    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "8000"))
    server = uvicorn.Server(
        uvicorn.Config(
            create_app(db),
            host=host,
            port=port,
            log_level="info",
        )
    )
    web_task = asyncio.create_task(server.serve())

    try:
        await dp.start_polling(bot)
    finally:
        server.should_exit = True
        scan_task.cancel()
        await asyncio.gather(
            scan_task,
            web_task,
            return_exceptions=True,
        )
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
