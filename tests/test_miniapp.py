import hashlib
import hmac
import json
import os
import shutil
import socket
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep, time
from unittest.mock import patch
from urllib.parse import urlencode
import requests
from telegram_bot import bot
from database.storage import read_orders, save_orders, set_favorite

TOKEN = "0:LOCAL_TEST"

def telegram_header(user, date=None, token=TOKEN):
    fields = {"auth_date": str(int(time()) if date is None else date), "query_id": "test", "user": json.dumps({"id": user})}
    text = "\n".join(key + "=" + fields[key] for key in sorted(fields))
    key = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(key, text.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)

class MiniAppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = Path(cls.enterClassContext(TemporaryDirectory()))
        project = Path(__file__).resolve().parents[1]
        for folder in ("web", "database", "settings", "miniapp_static"):
            shutil.copytree(project / folder, directory / folder, ignore=shutil.ignore_patterns("__pycache__"))
        cls.database = directory / "orders.sqlite3"
        save_orders([
            ("Скрипт Python", "https://kwork.ru/projects/1", "500 ₽", "Описание", "2026-11-27T12:00:00", "open"),
            ("Макет", "https://freelance.ru/task/view/2", None),
        ], cls.database)
        cls.order_id = next(row["id"] for row in read_orders(cls.database) if "Python" in row["title"])
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        cls.address = f"http://127.0.0.1:{port}"
        process = subprocess.Popen(
            [sys.executable, "-B", "-m", "uvicorn", "web.miniapp:app", "--port", str(port)],
            cwd=directory, env={**os.environ, "BOT_TOKEN": TOKEN},
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        def stop():
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=5)
        cls.addClassCleanup(stop)
        cls.session = cls.enterClassContext(requests.Session())
        cls.session.trust_env = False
        deadline = monotonic() + 10
        while monotonic() < deadline and process.poll() is None:
            try:
                if cls.session.get(cls.address + "/app/", timeout=1).ok:
                    return
            except requests.ConnectionError:
                pass
            sleep(0.1)
        raise RuntimeError("Не удалось запустить тестовую Mini App")

    def request(self, method, path, data=None, **params):
        headers = {"X-Telegram-Init-Data": data} if data is not None else {}
        return self.session.request(method, self.address + path, headers=headers, params=params, timeout=3)

    def test_public_page_and_assets_only(self):
        root = self.request("GET", "/")
        self.assertEqual(root.history[0].status_code, 307)
        self.assertTrue(root.url.endswith("/app/"))
        page = self.request("GET", "/app/")
        self.assertIn("Открой ленту", page.text)
        self.assertEqual(page.headers["Cache-Control"], "no-store")
        for path in ("/app/app.js", "/app/app.css"):
            self.assertEqual(self.request("GET", path).status_code, 200)
        for path in ("/orders", "/status", "/docs", "/favorites/42", "/notifications/42"):
            self.assertEqual(self.request("GET", path, telegram_header(42)).status_code, 404)

    def test_favorites_are_shared_with_storage_and_separate_by_user(self):
        orders = "/app/api/orders"
        favorite = f"/app/api/favorites/{self.order_id}"
        user = telegram_header(42)
        result = self.request("GET", orders, user, q="python", source="kwork")
        self.assertEqual([row["description"] for row in result.json()], ["Описание"])
        set_favorite(42, self.order_id, True, self.database)
        self.assertEqual(len(self.request("GET", orders, user, saved=True).json()), 1)
        self.assertEqual(self.request("GET", orders, telegram_header(43), saved=True, chat_id=42).json(), [])
        self.assertEqual(self.request("POST", favorite, user, favorite=False).json(), {"favorite": False})
        self.assertEqual(read_orders(self.database, favorite_chat=42), [])
        self.assertEqual(self.request("POST", favorite, user, favorite=True).status_code, 200)
        self.assertEqual(read_orders(self.database, favorite_chat=42)[0]["id"], self.order_id)

    def test_missing_changed_and_expired_signatures_cannot_write(self):
        valid = telegram_header(44)
        for invalid in (None, valid + "&user=%7B%22id%22%3A42%7D", valid.replace("query_id=test", "query_id=changed"),
                        telegram_header(44, int(time()) - 3700), telegram_header(44, token="0:OTHER_TOKEN")):
            self.assertEqual(self.request("GET", "/app/api/orders", invalid).status_code, 401)
            path = f"/app/api/favorites/{self.order_id}"
            self.assertEqual(self.request("POST", path, invalid, favorite=True).status_code, 401)
        self.assertEqual(read_orders(self.database, favorite_chat=44), [])

    def test_existing_bot_menu_and_optional_web_app_button(self):
        with patch.dict(os.environ, {"MINI_APP_URL": "http://example.com/app/"}):
            self.assertEqual(len(bot.reply_messages("/start", 42)), 1)
            self.assertIn("не подключена", bot.reply_messages("/app", 42)[0]["text"])
        with patch.dict(os.environ, {"MINI_APP_URL": "https://example.com/app"}):
            start = bot.reply_messages("/start", 42)
            self.assertEqual(start[0]["reply_markup"], bot.MENU)
            button = start[1]["reply_markup"]["inline_keyboard"][0][0]
            self.assertEqual(button, {"text": "Лента", "web_app": {"url": "https://example.com/app/"}})
            self.assertEqual(bot.reply_messages("/app", 42), start[1:])
if __name__ == "__main__":
    unittest.main()
