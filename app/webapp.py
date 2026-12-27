import hashlib
import hmac
import json
import os
import time
from urllib.parse import parse_qsl

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel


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
        # Telegram Mini Apps validation:
        # secret_key = HMAC_SHA256(key=bot_token, message="WebAppData")
        secret = hmac.new(
            token.encode(),
            b"WebAppData",
            hashlib.sha256,
        ).digest()
        calculated = hmac.new(
            secret,
            data_check.encode(),
            hashlib.sha256,
        ).hexdigest()

        if not hmac.compare_digest(calculated, received):
            return None

        user = json.loads(values.get("user", "{}"))
        return user.get("id")
    except (TypeError, ValueError, json.JSONDecodeError):
        return None


def create_app(db):
    app = FastAPI(title="Gift Hunter API")
    static_dir = os.path.join(
        os.path.dirname(os.path.dirname(__file__)),
        "webapp",
    )
    app.mount(
        "/assets",
        StaticFiles(directory=static_dir),
        name="assets",
    )
    token = os.getenv("BOT_TOKEN", "")

    async def current_user(authorization: str | None):
        if not authorization or not authorization.startswith("tma "):
            raise HTTPException(
                401,
                "Открой приложение через Telegram",
            )
        user_id = verify_init_data(authorization[4:], token)
        if not user_id:
            raise HTTPException(
                401,
                "Не удалось проверить Telegram-сессию",
            )
        await db.add_user(user_id)
        return user_id

    @app.get("/")
    async def index():
        return FileResponse(os.path.join(static_dir, "index.html"))

    @app.get("/api/dashboard")
    async def dashboard(
        authorization: str | None = Header(default=None),
    ):
        user_id = await current_user(authorization)
        settings = await db.get_user(user_id)
        events = await db.get_events(40)
        return {
            "user_id": user_id,
            "settings": settings,
            "events": events,
        }

    class Settings(BaseModel):
        enabled: bool = True
        event_types: str = "all"

    @app.put("/api/settings")
    async def update_settings(
        payload: Settings,
        authorization: str | None = Header(default=None),
    ):
        user_id = await current_user(authorization)
        await db.set_enabled(user_id, payload.enabled)
        await db.set_types(user_id, payload.event_types)
        return {
            "ok": True,
            "settings": await db.get_user(user_id),
        }

    return app
