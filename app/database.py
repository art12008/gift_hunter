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
            await db.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_events_event_key ON events(event_key)"
            )
            await db.commit()

    async def add_user(self, chat_id: int):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "INSERT OR IGNORE INTO users(chat_id) VALUES(?)", (chat_id,)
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
                "SELECT chat_id, event_types FROM users WHERE enabled=1"
            )
            return await cursor.fetchall()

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
            if row:
                return {"enabled": bool(row[0]), "event_types": row[1]}
            return {"enabled": True, "event_types": "all"}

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
                "(event_key,event_type,name,collection,owner,price,link,raw_json,recipient_chat_id,owner_link,owner_link_text) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    event_key, event_type, name, collection, owner,
                    price, link, raw_json, recipient_chat_id, owner_link, owner_link_text,
                ),
            )
            await db.commit()
            return cursor.rowcount > 0

    async def get_events(self, limit: int = 50, chat_id: int | None = None):
        allowed_collections = tuple(address.lower() for address in COLLECTIONS)
        placeholders = ",".join("?" for _ in allowed_collections)
        query = (
            "SELECT id,event_type,name,collection,owner,price,link,created_at,owner_link,owner_link_text "
            "FROM events "
            "WHERE (recipient_chat_id IS NULL OR recipient_chat_id=?) "
            "AND (event_type != 'nft_transfer' OR collection NOT LIKE '%:%' "
            f"OR lower(collection) IN ({placeholders})) "
            "ORDER BY id DESC LIMIT ?"
        )
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                query,
                (chat_id, *allowed_collections, limit),
            )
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
