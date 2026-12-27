"""Free TON NFT transfer watcher using the public TON Center API v3.

Unauthenticated TON Center access is limited to 1 request/second. Keep polling
slow and cache the last logical time. This detects NFT transfers, not the
Telegram Upgrade button itself.
"""
import asyncio
import html
import logging
import os
from urllib.parse import quote

import aiohttp

log = logging.getLogger(__name__)
BASE = os.getenv("TON_API_BASE", "https://toncenter.com/api/v3").rstrip("/")


def event_fields(item):
    nft = item.get("nft") or {}
    address = item.get("nft_address") or nft.get("address") or ""
    collection = item.get("nft_collection") or nft.get("collection") or ""
    owner = item.get("new_owner") or ""
    event_type = item.get("type") or "NFT transfer"
    name = nft.get("name") or item.get("name") or "TON NFT"
    lt = str(item.get("transaction_lt") or "")
    link = f"https://tonviewer.com/{quote(address)}" if address else "https://tonviewer.com/"
    return str(event_type), str(name), str(collection), str(owner), lt, link


def event_summary(item):
    event_type, name, collection, owner, lt, link = event_fields(item)
    old_owner = item.get("old_owner") or ""
    address = item.get("nft_address") or ""
    lines = [
        f"🎁 <b>{html.escape(name)}</b>",
        f"Событие: <code>{html.escape(event_type)}</code>",
    ]
    if collection:
        lines.append(f"Коллекция: <code>{html.escape(collection)}</code>")
    if old_owner:
        lines.append(f"Отправитель: <code>{html.escape(str(old_owner))}</code>")
    if owner:
        lines.append(f"Новый владелец: <code>{html.escape(str(owner))}</code>")
    if address:
        lines.append(f"NFT: <code>{html.escape(str(address))}</code>")
    if lt:
        lines.append(f"LT: <code>{html.escape(lt)}</code>")
    lines.append(f'<a href="{html.escape(link, quote=True)}">Открыть в Tonviewer</a>')
    lines.append(
        "<i>Это перевод NFT в блокчейне, а не подтверждение нажатия Upgrade "
        "или Telegram-аккаунта владельца.</i>"
    )
    return "\n".join(lines)


class GiftScanner:
    def __init__(self, bot, db, poll_seconds=15, collection_addresses=None):
        self.bot = bot
        self.db = db
        self.poll_seconds = max(15, int(poll_seconds))
        self.collection_addresses = {
            value.strip()
            for value in (collection_addresses or [])
            if value.strip()
        }
        self.session = None

    async def request(self, params):
        url = f"{BASE}/nft/transfers"
        async with self.session.get(
            url,
            params=params,
            timeout=aiohttp.ClientTimeout(total=30),
        ) as response:
            if response.status == 429:
                retry = int(response.headers.get("Retry-After", "2"))
                await asyncio.sleep(min(max(retry, 2), 30))
                return None
            response.raise_for_status()
            return await response.json()

    async def initialize_cursor(self):
        payload = await self.request({"limit": 1, "sort": "desc"})
        if not payload:
            return
        rows = payload.get("nft_transfers") or []
        if rows:
            lt = str(rows[0].get("transaction_lt") or "0")
            await self.db.set_state("ton_nft_last_lt", lt)
            log.info("TON NFT cursor initialized at LT %s", lt)
        else:
            await self.db.set_state("ton_nft_last_lt", "0")

    async def notify(self, item):
        collection = str(item.get("nft_collection") or "")
        if self.collection_addresses and collection not in self.collection_addresses:
            return

        inserted = await self.db.add_event(item)
        if not inserted:
            return

        summary = event_summary(item)
        for chat_id, event_types in await self.db.get_users():
            if event_types != "all" and "transfer" not in event_types.lower():
                continue
            try:
                await self.bot.send_message(
                    chat_id,
                    summary,
                    disable_web_page_preview=True,
                )
            except Exception:
                log.exception("Failed to notify chat %s", chat_id)

    async def run(self):
        self.session = aiohttp.ClientSession(
            headers={"accept": "application/json"}
        )
        try:
            cursor = await self.db.get_state("ton_nft_last_lt")
            if cursor is None:
                await self.initialize_cursor()

            while True:
                try:
                    cursor = await self.db.get_state("ton_nft_last_lt") or "0"
                    payload = await self.request({
                        "limit": 100,
                        "sort": "asc",
                        "start_lt": str(int(cursor) + 1),
                    })

                    if payload:
                        rows = payload.get("nft_transfers") or []
                        max_lt = int(cursor)

                        for item in rows:
                            await self.notify(item)
                            try:
                                max_lt = max(
                                    max_lt,
                                    int(item.get("transaction_lt") or 0),
                                )
                            except (TypeError, ValueError):
                                pass

                        if max_lt > int(cursor):
                            await self.db.set_state(
                                "ton_nft_last_lt",
                                str(max_lt),
                            )

                except asyncio.CancelledError:
                    raise
                except Exception:
                    log.exception("TON NFT transfer poll failed")

                await asyncio.sleep(self.poll_seconds)
        finally:
            await self.session.close()
