import asyncio
import hashlib
import html
import json
import logging
import os
from urllib.parse import quote

import aiohttp

log = logging.getLogger(__name__)


def ton_event_fields(item: dict):
    address = str(item.get("nft_address") or "")
    collection = str(item.get("nft_collection") or item.get("collection_address") or "")
    owner = str(item.get("new_owner") or "")
    lt = str(item.get("transaction_lt") or "")
    tx_hash = str(item.get("transaction_hash") or "")
    short = address[-6:] if address else "unknown"
    return {
        "event_type": "nft_transfer",
        "name": f"TON NFT · {short}",
        "collection": collection,
        "owner": owner,
        "price": lt,
        "link": f"https://tonviewer.com/{quote(address)}" if address else "https://tonviewer.com/",
        "nft_address": address,
        "transaction_lt": lt,
        "transaction_hash": tx_hash,
    }


def ton_event_text(item: dict):
    data = ton_event_fields(item)
    lines = [
        f"🎁 <b>{html.escape(data['name'])}</b>",
        "Событие: <code>NFT transfer</code>",
    ]
    if data["collection"]:
        lines.append(f"Коллекция: <code>{html.escape(data['collection'])}</code>")
    old_owner = item.get("old_owner")
    if old_owner:
        lines.append(f"Отправитель: <code>{html.escape(str(old_owner))}</code>")
    if data["owner"]:
        lines.append(f"Новый владелец: <code>{html.escape(data['owner'])}</code>")
    if data["nft_address"]:
        lines.append(f"NFT: <code>{html.escape(data['nft_address'])}</code>")
    if data["price"]:
        lines.append(f"LT: <code>{html.escape(data['price'])}</code>")
    lines.append(f'<a href="{html.escape(data["link"], quote=True)}">Открыть в Tonviewer</a>')
    return "\n".join(lines)


class TonNftScanner:
    """Poll public TON Center v3 for NFT transfers. No API key is required."""

    def __init__(self, bot, db, poll_seconds=30, collection_addresses=None):
        self.bot = bot
        self.db = db
        self.poll_seconds = max(15, int(poll_seconds))
        self.collection_addresses = list(dict.fromkeys(collection_addresses or []))
        self.base = os.getenv("TON_API_BASE", "https://toncenter.com/api/v3").rstrip("/")
        self.session = None
        self.last_request_at = 0.0

    async def request(self, params):
        loop = asyncio.get_running_loop()
        wait_for = 1.1 - (loop.time() - self.last_request_at)
        if wait_for > 0:
            await asyncio.sleep(wait_for)
        self.last_request_at = loop.time()
        async with self.session.get(
            f"{self.base}/nft/transfers",
            params=params,
            timeout=aiohttp.ClientTimeout(total=30),
        ) as response:
            if response.status == 429:
                retry = int(response.headers.get("Retry-After", "2"))
                await asyncio.sleep(min(max(retry, 2), 30))
                return None
            response.raise_for_status()
            return await response.json()

    async def initialize_cursor(self, scope):
        payload = await self.request({"limit": 1, "sort": "desc"})
        rows = (payload or {}).get("nft_transfers") or []
        last_lt = max((int(row.get("transaction_lt") or 0) for row in rows), default=0)
        await self.db.set_state(f"ton_nft_last_lt:{scope}", str(last_lt))
        log.info("Initialized TON NFT cursor for %s at LT %s", scope, last_lt)

    async def send_new_event(self, item):
        data = ton_event_fields(item)
        basis = f"ton:{data['nft_address']}:{data['transaction_lt']}:{data['owner']}"
        event_key = hashlib.sha256(basis.encode()).hexdigest()
        if not await self.db.add_event(data, event_key):
            return
        message = ton_event_text(item)
        for chat_id, event_types in await self.db.get_users():
            if event_types not in {"all", "transfer"}:
                continue
            try:
                await self.bot.send_message(
                    chat_id, message, disable_web_page_preview=True
                )
            except Exception:
                log.error("Unable to send TON event to chat %s", chat_id)

    async def scan_scope(self, scope):
        cursor_key = f"ton_nft_last_lt:{scope}"
        cursor = await self.db.get_state(cursor_key)
        if cursor is None:
            await self.initialize_cursor(scope)
            return

        params_base = {"limit": 100, "sort": "asc", "start_lt": str(cursor)}
        if scope != "all":
            params_base["collection_address"] = scope

        max_lt = int(cursor)
        offset = 0
        for _ in range(10):
            params = {**params_base, "offset": offset}
            payload = await self.request(params)
            if payload is None:
                return
            rows = payload.get("nft_transfers") or []
            if not rows:
                break
            for row in rows:
                if scope != "all":
                    row.setdefault("nft_collection", scope)
                await self.send_new_event(row)
                try:
                    max_lt = max(max_lt, int(row.get("transaction_lt") or 0))
                except (TypeError, ValueError):
                    pass
            if len(rows) < 100:
                break
            offset += len(rows)
        if max_lt > int(cursor):
            await self.db.set_state(cursor_key, str(max_lt))

    async def run(self):
        self.session = aiohttp.ClientSession(headers={"accept": "application/json"})
        scopes = self.collection_addresses or ["all"]
        try:
            for scope in scopes:
                if await self.db.get_state(f"ton_nft_last_lt:{scope}") is None:
                    await self.initialize_cursor(scope)
            while True:
                for scope in scopes:
                    try:
                        await self.scan_scope(scope)
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        log.exception("TON NFT scan failed for %s", scope)
                await asyncio.sleep(self.poll_seconds)
        finally:
            await self.session.close()


class TelegramGiftScanner:
    """Snapshot gift lists for explicitly watched Telegram users/channels.

    The Bot API does not expose a global stream of every Telegram user's gift
    upgrades. It does expose getUserGifts/getChatGifts for a known target.
    """

    def __init__(self, bot_token, db, poll_seconds=120):
        self.token = bot_token
        self.db = db
        self.poll_seconds = max(60, int(poll_seconds))
        self.session = None

    async def get_gifts(self, target_type, target_value):
        method = "getUserGifts" if target_type == "user" else "getChatGifts"
        param = "user_id" if target_type == "user" else "chat_id"
        offset = ""
        gifts = []
        for _ in range(10):
            async with self.session.post(
                f"https://api.telegram.org/bot{self.token}/{method}",
                json={
                    param: int(target_value) if target_type == "user" else target_value,
                    "limit": 100,
                    "offset": offset,
                },
                timeout=aiohttp.ClientTimeout(total=30),
            ) as response:
                body = await response.json()
                if response.status >= 400 or not body.get("ok"):
                    raise RuntimeError(body.get("description", "Telegram Bot API error"))
                result = body.get("result") or {}
            gifts.extend(result.get("gifts") or [])
            offset = result.get("next_offset") or ""
            if not offset:
                break
        return gifts

    @staticmethod
    def unique_gift_snapshot(gifts):
        snapshot = {}
        for owned in gifts:
            if owned.get("type") != "unique":
                continue
            gift = owned.get("gift") or {}
            key = str(gift.get("name") or f"{gift.get('gift_id', '')}:{gift.get('number', '')}")
            snapshot[key] = {
                "name": gift.get("name") or "Collectible Gift",
                "base_name": gift.get("base_name") or "",
                "number": gift.get("number"),
                "model": gift.get("model") or {},
                "symbol": gift.get("symbol") or {},
                "backdrop": gift.get("backdrop") or {},
                "send_date": owned.get("send_date"),
            }
        return snapshot

    async def notify_new_unique(self, watch, gift_key, gift_data):
        target_label = (
            f"user ID {watch['target_value']}"
            if watch["target_type"] == "user"
            else watch["target_value"]
        )
        name = gift_data.get("name") or "Collectible Gift"
        number = gift_data.get("number")
        base_name = gift_data.get("base_name")
        link = f"https://t.me/nft/{quote(name)}"
        model = gift_data.get("model") or {}
        symbol = gift_data.get("symbol") or {}
        backdrop = gift_data.get("backdrop") or {}
        lines = [
            "✨ <b>Обнаружен новый collectible gift</b>",
            f"Подарок: <b>{html.escape(name)}</b>",
            f"Отслеживаемый профиль: <code>{html.escape(target_label)}</code>",
        ]
        if number is not None:
            lines.append(f"Номер: <code>#{number}</code>")
        if base_name:
            lines.append(f"Коллекция: {html.escape(base_name)}")
        if model.get("name"):
            lines.append(f"Модель: {html.escape(str(model['name']))}")
        if model.get("rarity_per_mille") is not None:
            lines.append(f"Редкость модели: {model['rarity_per_mille'] / 10:g}%")
        if symbol.get("name"):
            lines.append(f"Символ: {html.escape(str(symbol['name']))}")
        if backdrop.get("name"):
            lines.append(f"Фон: {html.escape(str(backdrop['name']))}")
        lines.append(f'<a href="{html.escape(link, quote=True)}">Открыть подарок</a>')
        lines.append(
            "<i>Новый unique-подарок появился в списке профиля. Bot API не передаёт "
            "причину появления, поэтому это может быть апгрейд, перевод или покупка.</i>"
        )

        event = {
            "event_type": "telegram_unique_gift",
            "name": name,
            "collection": base_name or "Telegram Gifts",
            "owner": target_label,
            "price": f"#{number}" if number is not None else "",
            "link": link,
            "target_key": watch["target_key"],
            "gift_key": gift_key,
        }
        event_key = hashlib.sha256(
            f"tg-gift:{watch['chat_id']}:{watch['target_key']}:{gift_key}".encode()
        ).hexdigest()
        if await self.db.add_event(event, event_key, recipient_chat_id=watch["chat_id"]):
            settings = await self.db.get_user(watch["chat_id"])
            if not settings["enabled"] or settings["event_types"] not in {"all", "unique"}:
                return
            try:
                await self.session.post(
                    f"https://api.telegram.org/bot{self.token}/sendMessage",
                    json={
                        "chat_id": watch["chat_id"],
                        "text": "\n".join(lines),
                        "parse_mode": "HTML",
                        "disable_web_page_preview": True,
                    },
                    timeout=aiohttp.ClientTimeout(total=30),
                )
            except Exception:
                log.error("Unable to send Telegram Gift notification to chat %s", watch["chat_id"])

    async def scan_watch(self, watch):
        gifts = await self.get_gifts(watch["target_type"], watch["target_value"])
        current = self.unique_gift_snapshot(gifts)
        previous = json.loads(watch["snapshot_json"] or "{}")
        if watch["initialized"]:
            for key, gift_data in current.items():
                if key not in previous:
                    await self.notify_new_unique(watch, key, gift_data)
        await self.db.set_watch_snapshot(
            watch["chat_id"], watch["target_key"], current
        )

    async def run(self):
        self.session = aiohttp.ClientSession()
        try:
            while True:
                watches = await self.db.get_all_watches()
                for watch in watches:
                    try:
                        await self.scan_watch(watch)
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        log.error(
                            "Gift watch failed for %s (%s)",
                            watch.get("target_key"),
                            type(exc).__name__,
                        )
                    await asyncio.sleep(1)
                await asyncio.sleep(self.poll_seconds)
        finally:
            await self.session.close()
