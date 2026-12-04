import hmac
import json
import sqlite3
from pathlib import Path
from time import time
from typing import Literal
from urllib.parse import parse_qsl
from uuid import UUID
from fastapi import Depends, FastAPI, Header, HTTPException, Path as PathParam, Query
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field
from settings.config import get_bot_token
from settings.sources import SourceFilter, SourceId
from database.storage import (
    favorite_urls, hidden_order_urls, read_feed_filters, read_orders,
    record_feed_visit, responded_order_urls, save_feed_filters, set_order_hidden, set_order_responded,
)
from web.api import change_favorite, filter_orders, get_orders, list_favorites, source_name

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
ASSETS = Path(__file__).resolve().parents[1] / "miniapp_static"

class FeedFilters(BaseModel):
    q: str = Field(default="", max_length=100)
    source: SourceFilter = ""
    sources: list[SourceId] = Field(default_factory=list, max_length=3)
    sort: Literal["recent", "expensive", "cheap"] = "recent"
    payment: Literal["", "order", "hour"] = ""
    minimum: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    new_only: bool = False
    awaiting_response: bool = False

def telegram_user(init_data: str = Header(default="", alias="X-Telegram-Init-Data")):
    token = get_bot_token()
    if not token:
        raise HTTPException(status_code=503, detail="Лента пока не настроена.")
    try:
        if not init_data or len(init_data) > 8192:
            raise ValueError
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True, errors="strict", max_num_fields=32)
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise ValueError
        signature = fields.pop("hash")
        check = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
        secret = hmac.digest(b"WebAppData", token.encode(), "sha256")
        expected = hmac.digest(secret, check.encode(), "sha256").hex()
        if not signature.isascii() or not hmac.compare_digest(expected, signature):
            raise ValueError
        age = time() - int(fields["auth_date"])
        if not -60 <= age <= 3600:
            raise ValueError
        user = json.loads(fields["user"])
        chat_id = user["id"]
        if type(chat_id) is not int or not 0 < chat_id < 2**63:
            raise ValueError
        return chat_id
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
        raise HTTPException(status_code=401, detail="Открой ленту заново из чата с ботом.") from None

@app.middleware("http")
async def response_headers(request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response

@app.get("/")
def open_app():
    return RedirectResponse("/app/")

@app.get("/app/")
def page():
    return FileResponse(ASSETS / "index.html", headers={
        "Content-Security-Policy": "default-src 'self'; script-src 'self' https://telegram.org; style-src 'self' 'unsafe-inline'; connect-src 'self'; base-uri 'none'; object-src 'none'",
    })

@app.get("/app/app.css")
def stylesheet():
    return FileResponse(ASSETS / "app.css", media_type="text/css")

@app.get("/app/app.js")
def script():
    return FileResponse(ASSETS / "app.js", media_type="text/javascript")

@app.get("/app/icons/{source}.png")
def source_icon(source: Literal["kwork", "freelance"]):
    return FileResponse(ASSETS / "icons" / f"{source}.png", media_type="image/png")

@app.get("/app/api/orders")
def orders(
    chat_id: int = Depends(telegram_user),
    q: str = Query(default="", max_length=100),
    source: list[SourceFilter] = Query(default=[], max_length=3),
    saved: bool = False,
    hidden: bool = False,
):
    if saved:
        rows = filter_orders(list_favorites(chat_id), q, source)
    else:
        rows = feed_orders(chat_id, q, source, hidden)
    return with_response_status(chat_id, rows)

def with_response_status(chat_id, rows):
    if not rows:
        return rows
    try:
        responded = responded_order_urls(chat_id)
    except sqlite3.Error:
        raise HTTPException(status_code=503, detail="Не удалось загрузить отметки об откликах") from None
    return [{**row, "responded": row["url"] in responded} for row in rows]

def feed_orders(chat_id, q, source, hidden=False):
    try:
        if hidden:
            rows = filter_orders(read_orders(hidden_chat=chat_id), q, source)
            saved = favorite_urls(chat_id)
            return [{**source_name(row), "is_favorite": row["url"] in saved} for row in rows]
        rows = get_orders(q=q, source="", limit=None, chat_id=chat_id)
        excluded = hidden_order_urls(chat_id)
        return filter_orders((row for row in rows if row["url"] not in excluded), "", source)
    except sqlite3.Error:
        raise HTTPException(status_code=503, detail="Не удалось загрузить заказы") from None

@app.post("/app/api/visit")
def open_feed(
    visit_id: UUID,
    q: str = Query(default="", max_length=100),
    source: list[SourceFilter] = Query(default=[], max_length=3),
    chat_id: int = Depends(telegram_user),
):
    try:
        previous = record_feed_visit(chat_id, str(visit_id))
    except sqlite3.Error:
        raise HTTPException(status_code=503, detail="Не удалось сохранить посещение ленты") from None
    return {"orders": with_response_status(chat_id, feed_orders(chat_id, q, source)), "previous_id": previous}

@app.get("/app/api/filters")
def get_feed_filters(chat_id: int = Depends(telegram_user)):
    try:
        return read_feed_filters(chat_id)
    except (sqlite3.Error, ValueError):
        raise HTTPException(status_code=503, detail="Не удалось загрузить фильтры") from None

@app.put("/app/api/filters/{section}")
def put_feed_filters(section: Literal["feed", "saved"], filters: FeedFilters, chat_id: int = Depends(telegram_user)):
    data = filters.model_dump()
    if section == "saved":
        data["new_only"] = False
    else:
        data["awaiting_response"] = False
    try:
        save_feed_filters(chat_id, section, data)
    except sqlite3.Error:
        raise HTTPException(status_code=503, detail="Не удалось сохранить фильтры") from None
    return data

@app.post("/app/api/favorites/{order_id}")
def favorite(
    order_id: int = PathParam(gt=0, lt=2**63),
    favorite: bool = Query(...),
    chat_id: int = Depends(telegram_user),
):
    return change_favorite(chat_id, order_id, favorite)

@app.post("/app/api/hidden/{order_id}")
def hide_order(
    order_id: int = PathParam(gt=0, lt=2**63),
    hidden: bool = Query(...),
    chat_id: int = Depends(telegram_user),
):
    try:
        set_order_hidden(chat_id, order_id, hidden)
    except ValueError:
        raise HTTPException(status_code=404, detail="Заказ не найден") from None
    except sqlite3.Error:
        raise HTTPException(status_code=503, detail="Не удалось изменить видимость заказа") from None
    return {"hidden": hidden}

@app.post("/app/api/responses/{order_id}")
def mark_response(
    order_id: int = PathParam(gt=0, lt=2**63),
    responded: bool = Query(...),
    chat_id: int = Depends(telegram_user),
):
    try:
        set_order_responded(chat_id, order_id, responded)
    except ValueError:
        raise HTTPException(status_code=404, detail="Заказ не найден") from None
    except sqlite3.Error:
        raise HTTPException(status_code=503, detail="Не удалось сохранить отметку об отклике") from None
    return {"responded": responded}
