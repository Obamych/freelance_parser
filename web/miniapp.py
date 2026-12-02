import hmac
import json
from pathlib import Path
from time import time
from typing import Literal
from urllib.parse import parse_qsl
from fastapi import Depends, FastAPI, Header, HTTPException, Path as PathParam, Query
from fastapi.responses import FileResponse, RedirectResponse
from settings.config import get_bot_token
from web.api import SOURCES, change_favorite, get_orders, list_favorites

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
ASSETS = Path(__file__).resolve().parents[1] / "miniapp_static"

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

@app.get("/app/api/orders")
def orders(
    chat_id: int = Depends(telegram_user),
    q: str = Query(default="", max_length=100),
    source: Literal["", "kwork", "freelance"] = "",
    saved: bool = False,
):
    if not saved:
        return get_orders(q=q, source=source, limit=None, chat_id=chat_id)
    query = q.strip().casefold()
    result = []
    for order in list_favorites(chat_id):
        if query not in order["title"].casefold():
            continue
        if source and not order["url"].startswith(SOURCES[source][0]):
            continue
        result.append(order)
    return result

@app.post("/app/api/favorites/{order_id}")
def favorite(
    order_id: int = PathParam(gt=0, lt=2**63),
    favorite: bool = Query(...),
    chat_id: int = Depends(telegram_user),
):
    return change_favorite(chat_id, order_id, favorite)
