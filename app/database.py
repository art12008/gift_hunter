import json
import hashlib

import aiosqlite

from app.gift_collections import COLLECTIONS


class Database:
    def __init__(self, path: str):
        self.path = path

    async def init(self):
        async with aiosqlite.connect(self.path) as db:
            await db.execute("""CREATE TABLE IF NOT EXISTS users (
                chat_id INTEGER PRIMARY KEY,
                enabled INTEGER NOT NULL DEFAULT 1,
                event_types TEXT NOT NULL DEFAULT 'all'
            )""")
            await db.execute(
                "CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT)"
            )
            await db.execute("""CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_key TEXT UNIQUE,
                event_type TEXT NOT NULL,
                name TEXT NOT NULL,
                collection TEXT,
                owner TEXT,
                price TEXT,
                link TEXT,
                raw_json TEXT,
                recipient_chat_id INTEGER,
                owner_link TEXT,
                owner_link_text TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )""")
            event_cursor = await db.execute("PRAGMA table_info(events)")
            event_columns = {row[1] for row in await event_cursor.fetchall()}
            if "event_key" not in event_columns:
                await db.execute("ALTER TABLE events ADD COLUMN event_key TEXT")
            if "recipient_chat_id" not in event_columns:
                await db.execute("ALTER TABLE events ADD COLUMN recipient_chat_id INTEGER")
            if "owner_link" not in event_columns:
                await db.execute("ALTER TABLE events ADD COLUMN owner_link TEXT")
            if "owner_link_text" not in event_columns:
                await db.execute("ALTER TABLE events ADD COLUMN owner_link_text TEXT")

            await db.execute("""CREATE TABLE IF NOT EXISTS gift_watches (
                chat_id INTEGER NOT NULL,
                target_key TEXT NOT NULL,
                target_type TEXT NOT NULL,
                target_value TEXT NOT NULL,
                snapshot_json TEXT NOT NULL DEFAULT '{}',
                initialized INTEGER NOT NULL DEFAULT 0,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(chat_id, target_key)
            )""")
            await db.execute("""CREATE TABLE IF NOT EXISTS user_collection_settings (
                chat_id INTEGER PRIMARY KEY,
                mode TEXT NOT NULL DEFAULT 'all'
            )""")
            await db.execute("""CREATE TABLE IF NOT EXISTS user_collections (
                chat_id INTEGER NOT NULL,
                collection_address TEXT NOT NULL,
                PRIMARY KEY(chat_id, collection_address)
            )""")
            await db.execute("""CREATE TABLE IF NOT EXISTS gift_wallets (
                owner_address TEXT PRIMARY KEY,
                username TEXT,
                domain TEXT,
                owner_link TEXT,
                checked_at TEXT
            )""")
            await db.execute("""CREATE TABLE IF NOT EXISTS gift_items (
                nft_address TEXT PRIMARY KEY,
                collection_address TEXT NOT NULL,
                collection_name TEXT NOT NULL,
                item_index TEXT,
                gift_name TEXT NOT NULL,
                image_url TEXT,
                model_name TEXT,
                model_rarity TEXT,
                backdrop_name TEXT,
                owner_address TEXT,
                last_transaction_lt TEXT,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )""")
            await db.execute(
                "CREATE INDEX IF NOT EXISTS idx_gift_items_collection "
                "ON gift_items(collection_address)"
            )
            await db.execute(
                "CREATE INDEX IF NOT EXISTS idx_gift_items_owner "
                "ON gift_items(owner_address)"
            )
            event_cursor = await db.execute("PRAGMA table_info(events)")
            event_columns = {row[1] for row in await event_cursor.fetchall()}
            if "collection_address" not in event_columns:
                await db.execute("ALTER TABLE events ADD COLUMN collection_address TEXT")
            await db.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_events_event_key ON events(event_key)"
            )
            await db.commit()

    async def add_user(self, chat_id: int):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "INSERT OR IGNORE INTO users(chat_id) VALUES(?)", (chat_id,)
            )
            await db.execute(
                "INSERT OR IGNORE INTO user_collection_settings(chat_id,mode) VALUES(?, 'all')",
                (chat_id,),
            )
            await db.commit()

    async def set_enabled(self, chat_id: int, enabled: bool):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "UPDATE users SET enabled=? WHERE chat_id=?",
                (int(enabled), chat_id),
            )
            await db.commit()

    async def set_types(self, chat_id: int, types: str):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "UPDATE users SET event_types=? WHERE chat_id=?",
                (types, chat_id),
            )
            await db.commit()

    async def get_users(self):
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT u.chat_id,u.event_types,COALESCE(s.mode,'all') "
                "FROM users u LEFT JOIN user_collection_settings s ON s.chat_id=u.chat_id "
                "WHERE u.enabled=1"
            )
            users = await cursor.fetchall()
            result = []
            for chat_id, event_types, mode in users:
                selected_cursor = await db.execute(
                    "SELECT collection_address FROM user_collections WHERE chat_id=?",
                    (chat_id,),
                )
                selected = {row[0].lower() for row in await selected_cursor.fetchall()}
                result.append((chat_id, event_types, mode, selected))
            return result

    async def upsert_gift_item(self, item: dict):
        owner_address = str(item.get("owner_address") or "")
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "INSERT INTO gift_items (nft_address,collection_address,collection_name,item_index,"
                "gift_name,image_url,model_name,model_rarity,backdrop_name,owner_address,last_transaction_lt) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(nft_address) DO UPDATE SET "
                "collection_address=excluded.collection_address,collection_name=excluded.collection_name,"
                "item_index=excluded.item_index,gift_name=excluded.gift_name,image_url=excluded.image_url,"
                "model_name=excluded.model_name,model_rarity=excluded.model_rarity,"
                "backdrop_name=excluded.backdrop_name,owner_address=excluded.owner_address,"
                "last_transaction_lt=excluded.last_transaction_lt,updated_at=CURRENT_TIMESTAMP",
                (
                    item["nft_address"], item["collection_address"], item["collection_name"],
                    str(item.get("item_index") or ""), item["gift_name"], item.get("image_url"),
                    item.get("model_name"), item.get("model_rarity"), item.get("backdrop_name"),
                    owner_address, str(item.get("last_transaction_lt") or ""),
                ),
            )
            if owner_address:
                await db.execute(
                    "INSERT OR IGNORE INTO gift_wallets(owner_address) VALUES(?)",
                    (owner_address,),
                )
            await db.commit()

    async def update_gift_item_owner(self, nft_address: str, owner_address: str):
        if not nft_address or not owner_address:
            return
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "UPDATE gift_items SET owner_address=?,updated_at=CURRENT_TIMESTAMP WHERE nft_address=?",
                (owner_address, nft_address),
            )
            await db.execute(
                "INSERT OR IGNORE INTO gift_wallets(owner_address) VALUES(?)",
                (owner_address,),
            )
            await db.commit()

    async def get_next_unchecked_wallet(self):
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT owner_address FROM gift_wallets WHERE checked_at IS NULL "
                "ORDER BY owner_address LIMIT 1"
            )
            row = await cursor.fetchone()
            return row[0] if row else None

    async def set_wallet_identity(
        self, owner_address: str, username: str | None, domain: str | None, owner_link: str | None
    ):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "INSERT INTO gift_wallets(owner_address,username,domain,owner_link,checked_at) "
                "VALUES(?,?,?,?,CURRENT_TIMESTAMP) "
                "ON CONFLICT(owner_address) DO UPDATE SET "
                "username=excluded.username,domain=excluded.domain,owner_link=excluded.owner_link,"
                "checked_at=CURRENT_TIMESTAMP",
                (owner_address, username, domain, owner_link),
            )
            await db.commit()

    async def get_holder_index_status(self, chat_id: int):
        settings = await self.get_user(chat_id)
        where = ""
        params = []
        if settings["collection_mode"] == "selected":
            selected = tuple(settings["collection_addresses"])
            if not selected:
                return {
                    "indexed_items": 0, "unique_wallets": 0,
                    "wallets_checked": 0, "wallets_pending": 0,
                    "profiles_found": 0,
                }
            placeholders = ",".join("?" for _ in selected)
            where = f"WHERE lower(i.collection_address) IN ({placeholders})"
            params.extend(selected)
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT COUNT(i.nft_address),"
                "COUNT(DISTINCT CASE WHEN i.owner_address IS NOT NULL AND i.owner_address != '' THEN i.owner_address END),"
                "COUNT(DISTINCT CASE WHEN w.checked_at IS NOT NULL THEN i.owner_address END),"
                "COUNT(DISTINCT CASE WHEN w.checked_at IS NULL THEN i.owner_address END),"
                "COUNT(DISTINCT CASE WHEN w.username IS NOT NULL THEN i.owner_address END) "
                "FROM gift_items i LEFT JOIN gift_wallets w ON w.owner_address=i.owner_address "
                + where,
                tuple(params),
            )
            row = await cursor.fetchone()
        return {
            "indexed_items": row[0] or 0,
            "unique_wallets": row[1] or 0,
            "wallets_checked": row[2] or 0,
            "wallets_pending": row[3] or 0,
            "profiles_found": row[4] or 0,
        }

    async def get_found_gift_items(self, chat_id: int, limit: int = 500):
        settings = await self.get_user(chat_id)
        query = (
            "SELECT i.nft_address,i.collection_address,i.collection_name,i.item_index,"
            "i.gift_name,i.image_url,i.model_name,i.model_rarity,i.backdrop_name,"
            "i.owner_address,w.username,w.domain,w.owner_link,i.updated_at "
            "FROM gift_items i JOIN gift_wallets w ON w.owner_address=i.owner_address "
            "WHERE w.username IS NOT NULL "
        )
        params = []
        if settings["collection_mode"] == "selected":
            selected = tuple(settings["collection_addresses"])
            if not selected:
                return []
            placeholders = ",".join("?" for _ in selected)
            query += f"AND lower(i.collection_address) IN ({placeholders}) "
            params.extend(selected)
        query += "ORDER BY i.updated_at DESC LIMIT ?"
        params.append(limit)
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(query, tuple(params))
            rows = await cursor.fetchall()
            fields = [
                "nft_address","collection_address","collection_name","item_index",
                "gift_name","image_url","model_name","model_rarity","backdrop_name",
                "owner_address","username","domain","owner_link","updated_at",
            ]
            return [dict(zip(fields, row)) for row in rows]

    async def get_active_collection_scopes(self):
        """Return the union of collections currently needed by user preferences."""
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT COALESCE(s.mode,'all') FROM users u "
                "LEFT JOIN user_collection_settings s ON s.chat_id=u.chat_id"
            )
            modes = [row[0] for row in await cursor.fetchall()]
            if not modes or "all" in modes:
                return list(COLLECTIONS.keys()) if modes else []
            cursor = await db.execute("SELECT DISTINCT collection_address FROM user_collections")
            return [row[0] for row in await cursor.fetchall()]

    async def get_state(self, key: str):
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT value FROM state WHERE key=?", (key,)
            )
            row = await cursor.fetchone()
            return row[0] if row else None

    async def set_state(self, key: str, value: str):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "INSERT INTO state(key,value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, str(value)),
            )
            await db.commit()

    async def get_user(self, chat_id: int):
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT enabled,event_types FROM users WHERE chat_id=?", (chat_id,)
            )
            row = await cursor.fetchone()
            settings_cursor = await db.execute(
                "SELECT mode FROM user_collection_settings WHERE chat_id=?", (chat_id,)
            )
            settings_row = await settings_cursor.fetchone()
            selected_cursor = await db.execute(
                "SELECT collection_address FROM user_collections WHERE chat_id=? ORDER BY collection_address",
                (chat_id,),
            )
            selected = [item[0] for item in await selected_cursor.fetchall()]
            return {
                "enabled": bool(row[0]) if row else True,
                "event_types": row[1] if row else "all",
                "collection_mode": settings_row[0] if settings_row else "all",
                "collection_addresses": selected,
            }

    async def set_collection_preferences(
        self, chat_id: int, mode: str, collection_addresses: list[str]
    ):
        if mode not in {"all", "selected"}:
            raise ValueError("Invalid collection mode")
        allowed = {address.lower() for address in COLLECTIONS}
        normalized = sorted({str(address).lower() for address in collection_addresses})
        if any(address not in allowed for address in normalized):
            raise ValueError("Unknown Telegram gift collection")
        if mode == "selected" and not normalized:
            raise ValueError("Select at least one gift collection")
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "INSERT INTO user_collection_settings(chat_id,mode) VALUES(?,?) "
                "ON CONFLICT(chat_id) DO UPDATE SET mode=excluded.mode",
                (chat_id, mode),
            )
            await db.execute("DELETE FROM user_collections WHERE chat_id=?", (chat_id,))
            if normalized:
                await db.executemany(
                    "INSERT INTO user_collections(chat_id,collection_address) VALUES(?,?)",
                    [(chat_id, address) for address in normalized],
                )
            await db.commit()
        return await self.get_user(chat_id)

    async def add_event(
        self,
        item: dict,
        event_key: str | None = None,
        recipient_chat_id: int | None = None,
    ):
        event_type = str(item.get("event_type") or item.get("type") or "NFT event")
        name = str(item.get("name") or item.get("title") or "TON NFT")
        collection = str(item.get("collection") or item.get("nft_collection") or "")
        owner = str(item.get("owner") or item.get("new_owner") or "")
        price = str(item.get("price") or item.get("number") or item.get("transaction_lt") or "")
        link = str(item.get("link") or "https://tonviewer.com/")
        collection_address = str(item.get("collection_address") or item.get("nft_collection") or "").lower()
        owner_link = str(item.get("owner_link") or "")
        owner_link_text = str(item.get("owner_link_text") or "")
        raw_json = json.dumps(item, ensure_ascii=False)
        if not event_key:
            basis = ":".join([
                event_type,
                str(item.get("nft_address") or item.get("address") or ""),
                str(item.get("transaction_lt") or item.get("number") or name),
                owner,
            ])
            event_key = hashlib.sha256(basis.encode()).hexdigest()

        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "INSERT OR IGNORE INTO events "
                "(event_key,event_type,name,collection,owner,price,link,raw_json,recipient_chat_id,owner_link,owner_link_text,collection_address) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    event_key, event_type, name, collection, owner,
                    price, link, raw_json, recipient_chat_id, owner_link, owner_link_text, collection_address,
                ),
            )
            await db.commit()
            return cursor.rowcount > 0

    async def get_events(self, limit: int = 50, chat_id: int | None = None):
        user_settings = await self.get_user(chat_id) if chat_id is not None else {
            "collection_mode": "all", "collection_addresses": []
        }
        query = (
            "SELECT id,event_type,name,collection,owner,price,link,created_at,owner_link,owner_link_text "
            "FROM events WHERE (recipient_chat_id IS NULL OR recipient_chat_id=?) "
        )
        params = [chat_id]
        if user_settings["collection_mode"] == "selected":
            selected = tuple(user_settings["collection_addresses"])
            if selected:
                placeholders = ",".join("?" for _ in selected)
                query += (
                    "AND (event_type != 'nft_transfer' OR lower(collection_address) IN "
                    f"({placeholders}) OR lower(collection) IN ({placeholders})) "
                )
                params.extend(selected)
                params.extend(selected)
            else:
                query += "AND event_type != 'nft_transfer' "
        query += "ORDER BY id DESC LIMIT ?"
        params.append(limit)
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(query, tuple(params))
            rows = await cursor.fetchall()
            fields = [
                "id", "event_type", "name", "collection",
                "owner", "price", "link", "created_at", "owner_link", "owner_link_text"
            ]
            return [dict(zip(fields, row)) for row in rows]

    async def add_watch(self, chat_id: int, target_type: str, target_value: str):
        target_key = f"{target_type}:{target_value.lower()}"
        async with aiosqlite.connect(self.path) as db:
            existing = await db.execute(
                "SELECT 1 FROM gift_watches WHERE chat_id=? AND target_key=?",
                (chat_id, target_key),
            )
            if await existing.fetchone():
                return target_key
            count_cursor = await db.execute(
                "SELECT COUNT(*) FROM gift_watches WHERE chat_id=?",
                (chat_id,),
            )
            count = (await count_cursor.fetchone())[0]
            if count >= 10:
                return None
            await db.execute(
                "INSERT INTO gift_watches"
                "(chat_id,target_key,target_type,target_value) VALUES(?,?,?,?)",
                (chat_id, target_key, target_type, target_value),
            )
            await db.commit()
        return target_key

    async def remove_watch(self, chat_id: int, target_type: str, target_value: str):
        target_key = f"{target_type}:{target_value.lower()}"
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "DELETE FROM gift_watches WHERE chat_id=? AND target_key=?",
                (chat_id, target_key),
            )
            await db.commit()
            return cursor.rowcount > 0

    async def get_watches_for_chat(self, chat_id: int):
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT target_type,target_value FROM gift_watches "
                "WHERE chat_id=? ORDER BY created_at DESC", (chat_id,)
            )
            return [
                {"target_type": row[0], "target_value": row[1]}
                for row in await cursor.fetchall()
            ]

    async def get_all_watches(self):
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT chat_id,target_key,target_type,target_value,snapshot_json,initialized "
                "FROM gift_watches"
            )
            rows = await cursor.fetchall()
            keys = [
                "chat_id", "target_key", "target_type", "target_value",
                "snapshot_json", "initialized"
            ]
            return [dict(zip(keys, row)) for row in rows]

    async def set_watch_snapshot(self, chat_id: int, target_key: str, snapshot: dict):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "UPDATE gift_watches SET snapshot_json=?,initialized=1 "
                "WHERE chat_id=? AND target_key=?",
                (json.dumps(snapshot, ensure_ascii=False), chat_id, target_key),
            )
            await db.commit()
