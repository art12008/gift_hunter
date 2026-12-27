import aiosqlite


class Database:
    def __init__(self, path):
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
                event_type TEXT,
                name TEXT,
                collection TEXT,
                owner TEXT,
                price TEXT,
                link TEXT,
                raw_json TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                event_key TEXT
            )""")
            cursor = await db.execute("PRAGMA table_info(events)")
            columns = {row[1] for row in await cursor.fetchall()}
            if "event_key" not in columns:
                await db.execute("ALTER TABLE events ADD COLUMN event_key TEXT")
            await db.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_events_event_key ON events(event_key)"
            )
            await db.commit()

    async def add_user(self, chat_id):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "INSERT OR IGNORE INTO users(chat_id) VALUES(?)",
                (chat_id,),
            )
            await db.commit()

    async def set_enabled(self, chat_id, enabled):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "UPDATE users SET enabled=? WHERE chat_id=?",
                (int(enabled), chat_id),
            )
            await db.commit()

    async def set_types(self, chat_id, types):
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

    async def get_state(self, key):
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT value FROM state WHERE key=?",
                (key,),
            )
            row = await cursor.fetchone()
            return row[0] if row else None

    async def set_state(self, key, value):
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "INSERT INTO state(key,value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )
            await db.commit()

    async def get_user(self, chat_id):
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT enabled,event_types FROM users WHERE chat_id=?",
                (chat_id,),
            )
            row = await cursor.fetchone()
            if row:
                return {"enabled": bool(row[0]), "event_types": row[1]}
            return {"enabled": True, "event_types": "all"}

    async def add_event(self, item):
        import hashlib
        import json

        from app.scanner import event_fields

        fields = event_fields(item)
        event_key_source = (
            str(item.get("nft_address", ""))
            + ":"
            + str(item.get("transaction_lt", ""))
            + ":"
            + str(item.get("new_owner", ""))
        )
        event_key = hashlib.sha256(event_key_source.encode()).hexdigest()

        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "INSERT OR IGNORE INTO events"
                "(event_type,name,collection,owner,price,link,raw_json,event_key) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (*fields, json.dumps(item, ensure_ascii=False), event_key),
            )
            await db.commit()
            return cursor.rowcount > 0

    async def get_events(self, limit=40):
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute(
                "SELECT id,event_type,name,collection,owner,price,link,created_at "
                "FROM events ORDER BY id DESC LIMIT ?",
                (limit,),
            )
            rows = await cursor.fetchall()
            keys = [
                "id", "event_type", "name", "collection",
                "owner", "price", "link", "created_at"
            ]
            return [dict(zip(keys, row)) for row in rows]
