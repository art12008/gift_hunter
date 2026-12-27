import hashlib
import hmac
import json
import os
import time
from urllib.parse import parse_qsl

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.gift_collections import COLLECTIONS


def verify_init_data(init_data: str, token: str):
    if not init_data or not token:
        return None
    values = dict(parse_qsl(init_data, keep_blank_values=True))
    received = values.pop("hash", None)
    if not received:
        return None
    try:
        auth_date = int(values.get("auth_date", "0") or 0)
        if not auth_date or abs(time.time() - auth_date) > 86400:
            return None
        data_check = "\n".join(
            f"{key}={value}" for key, value in sorted(values.items())
        )
        secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
        calculated = hmac.new(secret, data_check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calculated, received):
            return None
        user = json.loads(values.get("user", "{}"))
        return user.get("id")
    except (TypeError, ValueError, json.JSONDecodeError):
        return None


def create_app(db):
    app = FastAPI(title="Gift Hunter API")
    static_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "webapp")
    app.mount("/assets", StaticFiles(directory=static_dir), name="assets")
    token = os.getenv("BOT_TOKEN", "")

    async def current_user(authorization: str | None):
        if not authorization or not authorization.startswith("tma "):
            raise HTTPException(401, "Открой Mini App через Telegram")
        user_id = verify_init_data(authorization[4:], token)
        if not user_id:
            raise HTTPException(401, "Не удалось проверить Telegram-сессию")
        await db.add_user(user_id)
        return user_id

    @app.get("/healthz")
    async def healthz():
        return {"ok": True, "service": "gift-hunter"}

    @app.get("/")
    async def index():
        return FileResponse(os.path.join(static_dir, "index.html"))

    @app.get("/api/dashboard")
    async def dashboard(authorization: str | None = Header(default=None)):
        user_id = await current_user(authorization)
        return {
            "user_id": user_id,
            "settings": await db.get_user(user_id),
            "events": await db.get_events(60, user_id),
            "holders": await db.get_found_gift_items(user_id, 500),
            "holder_index_status": await db.get_holder_index_status(user_id),
            "watches": await db.get_watches_for_chat(user_id),
            "collections": [
                {"address": address, "name": name}
                for address, name in sorted(COLLECTIONS.items(), key=lambda item: item[1].casefold())
            ],
        }

    class Settings(BaseModel):
        enabled: bool = True
        event_types: str = "all"

    class WatchRequest(BaseModel):
        target_type: str
        target_value: str

    class CollectionPreferences(BaseModel):
        mode: str = "all"
        collection_addresses: list[str] = Field(default_factory=list)

    @app.put("/api/collection-preferences")
    async def update_collection_preferences(
        payload: CollectionPreferences,
        authorization: str | None = Header(default=None),
    ):
        user_id = await current_user(authorization)
        try:
            settings = await db.set_collection_preferences(
                user_id, payload.mode, payload.collection_addresses
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"ok": True, "settings": settings}

    @app.put("/api/settings")
    async def update_settings(
        payload: Settings,
        authorization: str | None = Header(default=None),
    ):
        user_id = await current_user(authorization)
        if payload.event_types not in {"all", "transfer", "unique"}:
            raise HTTPException(400, "Недопустимый фильтр")
        await db.set_enabled(user_id, payload.enabled)
        await db.set_types(user_id, payload.event_types)
        return {"ok": True, "settings": await db.get_user(user_id)}

    @app.post("/api/watches")
    async def add_watch(
        payload: WatchRequest,
        authorization: str | None = Header(default=None),
    ):
        user_id = await current_user(authorization)
        kind = payload.target_type
        value = payload.target_value.strip()
        if kind == "user":
            if not value.isdigit():
                raise HTTPException(400, "Для пользователя нужен числовой Telegram ID")
        elif kind == "chat":
            if not value.startswith("@") or len(value) < 3:
                raise HTTPException(400, "Для канала нужен @username")
        else:
            raise HTTPException(400, "Тип цели должен быть user или chat")
        watch = await db.add_watch(user_id, kind, value)
        if watch is None:
            raise HTTPException(400, "Можно отслеживать не более 10 целей на один аккаунт")
        return {"ok": True, "watches": await db.get_watches_for_chat(user_id)}

    @app.delete("/api/watches")
    async def remove_watch(
        target_type: str,
        target_value: str,
        authorization: str | None = Header(default=None),
    ):
        user_id = await current_user(authorization)
        if target_type not in {"user", "chat"}:
            raise HTTPException(400, "Недопустимый тип цели")
        await db.remove_watch(user_id, target_type, target_value)
        return {"ok": True, "watches": await db.get_watches_for_chat(user_id)}

    return app
