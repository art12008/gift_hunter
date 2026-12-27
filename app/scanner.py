import asyncio
import hashlib
import html
import json
import logging
import os
import re
from urllib.parse import quote

import aiohttp

from app.gift_collections import COLLECTIONS

log = logging.getLogger(__name__)


def owner_identity_from_dns(owner_address: str, payload: dict):
    """Return a safe display label and best-effort public contact for a TON wallet."""
    wallet_url = (
        f"https://tonviewer.com/{quote(owner_address)}"
        if owner_address
        else "https://tonviewer.com/"
    )
    fallback = {
        "label": "Публичный профиль не найден",
        "link": wallet_url,
        "link_text": "Открыть кошелёк",
        "username": None,
        "domain": None,
    }

    records = (payload or {}).get("records") or []
    candidates = []
    for record in records:
        domain = str(record.get("domain") or "").strip().lower().rstrip(".")
        if domain.endswith(".t.me"):
            username = domain[:-5]
            if re.fullmatch(r"[a-z0-9_]{1,32}", username):
                candidates.append((0, {
                    "label": f"@{username}",
                    "link": f"https://t.me/{username}",
                    "link_text": "Открыть Telegram",
                    "username": username,
                    "domain": domain,
                }))
        elif domain.endswith(".ton"):
            if re.fullmatch(r"[a-z0-9-]{1,63}\.ton", domain):
                candidates.append((1, {
                    "label": domain,
                    "link": wallet_url,
                    "link_text": "Открыть кошелёк",
                    "username": None,
                    "domain": domain,
                }))

    if not candidates:
        return fallback
    candidates.sort(key=lambda pair: pair[0])
    return candidates[0][1]


def ton_event_fields(item: dict, owner_info: dict | None = None):
    address = str(item.get("nft_address") or "")
    collection_address = str(item.get("nft_collection") or item.get("collection_address") or "")
    owner_address = str(item.get("new_owner") or "")
    short = address[-6:].upper() if address else "NFT"
    collection_name = COLLECTIONS.get(collection_address.lower(), "Telegram Gift")
    owner_info = owner_info or owner_identity_from_dns(owner_address, {})
    return {
        "event_type": "nft_transfer",
        "name": f"{collection_name} · #{short}",
        "collection": collection_name,
        "owner": owner_info["label"],
        "owner_link": owner_info["link"],
        "owner_link_text": owner_info["link_text"],
        "price": "",
        "link": f"https://tonviewer.com/{quote(address)}" if address else "https://tonviewer.com/",
        "nft_address": address,
        "owner_address": owner_address,
        "collection_address": collection_address,
        "transaction_lt": str(item.get("transaction_lt") or ""),
    }


def ton_event_text(data: dict):
    owner_link = html.escape(data["owner_link"], quote=True)
    owner_label = html.escape(data["owner"])
    nft_link = html.escape(data["link"], quote=True)
    lines = [
        f"🎁 <b>{html.escape(data['name'])}</b>",
        f'Новый владелец: <a href="{owner_link}">{owner_label}</a>',
        f'<a href="{nft_link}">Открыть подарок</a>',
    ]
    if data["owner_link_text"] == "Открыть Telegram":
        lines.insert(2, "<i>Имя найдено через публичную привязку TON DNS.</i>")
    else:
        lines.insert(2, f'<a href="{owner_link}">{html.escape(data["owner_link_text"])}</a>')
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
        self.owner_cache = {}

    async def request(self, params, endpoint="/nft/transfers"):
        loop = asyncio.get_running_loop()
        wait_for = 1.1 - (loop.time() - self.last_request_at)
        if wait_for > 0:
            await asyncio.sleep(wait_for)
        self.last_request_at = loop.time()
        async with self.session.get(
            f"{self.base}{endpoint}",
            params=params,
            timeout=aiohttp.ClientTimeout(total=30),
        ) as response:
            if response.status == 429:
                try:
                    retry = int(response.headers.get("Retry-After", "2"))
                except (TypeError, ValueError):
                    retry = 2
                await asyncio.sleep(min(max(retry, 2), 30))
                return None
            response.raise_for_status()
            return await response.json()

    async def resolve_owner(self, owner_address):
        key = str(owner_address or "").lower()
        if key in self.owner_cache:
            return self.owner_cache[key]
        if not owner_address:
            return owner_identity_from_dns("", {})
        try:
            payload = await self.request(
                {"wallet": owner_address, "limit": 10},
                endpoint="/dns/records",
            )
            if payload is None:
                info = owner_identity_from_dns(owner_address, {})
                info["lookup_failed"] = True
                return info
            info = owner_identity_from_dns(owner_address, payload)
            self.owner_cache[key] = info
            return info
        except Exception as exc:
            log.debug("TON DNS lookup failed for owner %s: %s", owner_address[-8:], type(exc).__name__)
            info = owner_identity_from_dns(owner_address, {})
            info["lookup_failed"] = True
            return info

    async def initialize_cursor(self, scope):
        params = {"limit": 1, "sort": "desc"}
        if scope != "all":
            params["collection_address"] = scope
        payload = await self.request(params)
        if payload is None:
            log.warning("TON transfer cursor initialization deferred for %s", scope)
            return
        rows = (payload or {}).get("nft_transfers") or []
        last_lt = max((int(row.get("transaction_lt") or 0) for row in rows), default=0)
        await self.db.set_state(f"ton_nft_last_lt:{scope}", str(last_lt))
        log.info("Initialized TON NFT cursor for %s at LT %s", scope, last_lt)

    async def send_new_event(self, item):
        owner_address = str(item.get("new_owner") or "")
        owner_info = await self.resolve_owner(owner_address)
        if owner_address and not owner_info.get("lookup_failed"):
            await self.db.set_wallet_identity(
                owner_address, owner_info.get("username"), owner_info.get("domain"), owner_info.get("link")
            )
        await self.db.update_gift_item_owner(
            str(item.get("nft_address") or ""), owner_address
        )
        data = ton_event_fields(item, owner_info)
        basis = f"ton:{data['nft_address']}:{data['transaction_lt']}:{data['owner_address']}"
        event_key = hashlib.sha256(basis.encode()).hexdigest()
        if not await self.db.add_event(data, event_key):
            return
        message = ton_event_text(data)
        collection_address = data["collection_address"].lower()
        for chat_id, event_types, collection_mode, selected_collections in await self.db.get_users():
            if event_types not in {"all", "transfer"}:
                continue
            if collection_mode == "selected" and collection_address not in selected_collections:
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

    @staticmethod
    def gift_metadata(item: dict, collection_name: str, metadata_entry: dict | None = None):
        content = item.get("content") or {}
        if isinstance(content, str):
            try:
                content = json.loads(content)
            except (TypeError, ValueError):
                content = {}
        if not isinstance(content, dict):
            content = {}

        metadata_entry = metadata_entry or {}
        token_info = metadata_entry.get("token_info") or []
        token_metadata = token_info[0] if token_info and isinstance(token_info[0], dict) else {}
        merged_content = dict(token_metadata)
        merged_content.update(content)
        content = merged_content

        name = str(content.get("name") or "").strip()
        image_url = str(content.get("image") or content.get("image_url") or "").strip()
        if image_url.startswith("ipfs://"):
            image_url = "https://ipfs.io/ipfs/" + image_url[len("ipfs://"):].lstrip("/")
        attributes = content.get("attributes") or []
        if not attributes:
            extra = content.get("extra") or {}
            if isinstance(extra, dict):
                attributes = extra.get("attributes") or []
        if not isinstance(attributes, list):
            attributes = []
        traits = {}
        for attribute in attributes:
            if isinstance(attribute, dict):
                trait = str(attribute.get("trait_type") or attribute.get("trait") or "").strip().lower()
                value = attribute.get("value")
                if trait and value is not None:
                    traits[trait] = str(value)
        model_name = traits.get("model")
        model_rarity = (
            traits.get("model rarity")
            or traits.get("rarity")
            or traits.get("model_rarity")
        )
        backdrop_name = traits.get("backdrop")
        item_index = str(item.get("index") or "")
        if not name:
            name = f"{collection_name} #{item_index}" if item_index else collection_name
        return {
            "nft_address": str(item.get("address") or ""),
            "collection_address": str(item.get("collection_address") or "").lower(),
            "collection_name": collection_name,
            "item_index": item_index,
            "gift_name": name,
            "image_url": image_url or None,
            "model_name": model_name,
            "model_rarity": model_rarity,
            "backdrop_name": backdrop_name,
            "owner_address": str(item.get("real_owner") or item.get("owner_address") or ""),
            "last_transaction_lt": str(item.get("last_transaction_lt") or ""),
        }

    async def scan_holder_collection_page(self, scope: str):
        offset_key = f"gift_items_offset:{scope}"
        try:
            offset = int(await self.db.get_state(offset_key) or 0)
        except (TypeError, ValueError):
            offset = 0
        payload = await self.request(
            {"collection_address": scope, "limit": 1000, "offset": offset},
            endpoint="/nft/items",
        )
        if payload is None:
            return
        rows = (payload or {}).get("nft_items") or []
        if not rows:
            await self.db.set_state(offset_key, "0")
            return

        collection_name = COLLECTIONS.get(scope.lower(), "Telegram Gift")
        metadata_map = (payload or {}).get("metadata") or {}
        address_book = (payload or {}).get("address_book") or {}
        for item in rows:
            item_address = str(item.get("address") or "")
            metadata_entry = (
                metadata_map.get(item_address)
                or metadata_map.get(item_address.lower())
                or {}
            )
            prepared = self.gift_metadata(item, collection_name, metadata_entry)
            if prepared["nft_address"]:
                await self.db.upsert_gift_item(prepared)

            owner_address = prepared["owner_address"]
            if owner_address:
                address_info = (
                    address_book.get(owner_address)
                    or address_book.get(owner_address.lower())
                    or {}
                )
                domain = str(address_info.get("domain") or "")
                if domain.lower().endswith(".t.me"):
                    owner_info = owner_identity_from_dns(
                        owner_address, {"records": [{"domain": domain}]}
                    )
                    if owner_info.get("username"):
                        await self.db.set_wallet_identity(
                            owner_address,
                            owner_info["username"],
                            owner_info["domain"],
                            owner_info["link"],
                        )
                        self.owner_cache[owner_address.lower()] = owner_info

        next_offset = 0 if len(rows) < 1000 else offset + len(rows)
        await self.db.set_state(offset_key, str(next_offset))
        log.info(
            "Indexed %s current gift holders from collection %s (offset %s)",
            len(rows), collection_name, offset,
        )

    async def process_pending_wallet_identities(self, limit: int = 10):
        for _ in range(max(1, int(limit))):
            owner_address = await self.db.get_next_unchecked_wallet()
            if not owner_address:
                return
            owner_info = await self.resolve_owner(owner_address)
            if owner_info.get("lookup_failed"):
                return
            await self.db.set_wallet_identity(
                owner_address,
                owner_info.get("username"),
                owner_info.get("domain"),
                owner_info.get("link"),
            )

    async def scan_one_holder_collection(self, scopes: list[str]):
        if not scopes:
            return
        try:
            cursor = int(await self.db.get_state("gift_items_scope_cursor") or 0)
        except (TypeError, ValueError):
            cursor = 0
        index = cursor % len(scopes)
        scope = scopes[index]
        await self.db.set_state("gift_items_scope_cursor", str((index + 1) % len(scopes)))
        await self.scan_holder_collection_page(scope)

    async def run(self):
        self.session = aiohttp.ClientSession(headers={"accept": "application/json"})
        try:
            while True:
                scopes = self.collection_addresses or await self.db.get_active_collection_scopes()
                try:
                    await self.scan_one_holder_collection(scopes)
                    await self.process_pending_wallet_identities(limit=10)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    log.exception("Gift holder inventory update failed")

                for scope in scopes:
                    if await self.db.get_state(f"ton_nft_last_lt:{scope}") is None:
                        await self.initialize_cursor(scope)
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
