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
from uuid import uuid4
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

    def request(self, method, path, data=None, body=None, **params):
        headers = {"X-Telegram-Init-Data": data} if data is not None else {}
        return self.session.request(method, self.address + path, headers=headers, params=params, json=body, timeout=3)

    def test_public_page_and_assets_only(self):
        root = self.request("GET", "/")
        self.assertEqual(root.history[0].status_code, 307)
        self.assertTrue(root.url.endswith("/app/"))
        page = self.request("GET", "/app/")
        self.assertIn("Открой ленту", page.text)
        self.assertEqual(page.headers["Cache-Control"], "no-store")
        for path in ("/app/app.js", "/app/app.css"):
            self.assertEqual(self.request("GET", path).status_code, 200)
        for source in ("kwork", "freelance"):
            icon = self.request("GET", f"/app/icons/{source}.png")
            self.assertEqual(icon.status_code, 200)
            self.assertEqual(icon.headers["Content-Type"], "image/png")
            self.assertTrue(icon.content.startswith(b"\x89PNG\r\n\x1a\n"))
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

    def test_visit_filters_by_discovery_and_is_personal(self):
        path = "/app/api/visit"
        first, second = str(uuid4()), str(uuid4())
        user = telegram_header(55)
        self.assertEqual(self.request("POST", path, visit_id=first).status_code, 401)
        self.assertIsNone(self.request("POST", path, user, visit_id=first).json()["previous_id"])
        save_orders([("Сделать модель", "https://kwork.ru/projects/303", None, "Python для Blender")], self.database)
        data = self.request("POST", path, user, visit_id=second).json()
        self.assertEqual([row["title"] for row in data["orders"] if row["id"] > data["previous_id"]], ["Сделать модель"])
        self.assertEqual(self.request("POST", path, user, visit_id=second).json()["previous_id"], data["previous_id"])
        self.assertIsNone(self.request("POST", path, telegram_header(56), visit_id=second).json()["previous_id"])
        found = self.request("GET", "/app/api/orders", user, q="PYTHON", source="kwork").json()
        self.assertEqual([row["title"] for row in found], ["Скрипт Python", "Сделать модель"])
        for row in found:
            set_favorite(55, row["id"], True, self.database)
        saved = self.request("GET", "/app/api/orders", user, q="python", saved=True).json()
        self.assertEqual([row["id"] for row in saved], [row["id"] for row in found])

    def test_filters_persist_by_user_and_section(self):
        path = "/app/api/filters"
        user = telegram_header(78)
        feed = {"q": "Python", "source": "kwork", "sources": [], "sort": "cheap", "payment": "hour", "minimum": 500.5, "new_only": True, "awaiting_response": False}
        self.assertEqual(self.request("GET", path, user).json(), {})
        self.assertEqual(self.request("PUT", path + "/feed", body=feed).status_code, 401)
        self.assertEqual(self.request("PUT", path + "/feed", user, body=feed).json(), feed)
        saved = self.request("PUT", path + "/saved", user, body={"source": "freelance", "new_only": True, "awaiting_response": True}).json()
        self.assertFalse(saved["new_only"])
        self.assertTrue(saved["awaiting_response"])
        self.assertEqual(self.request("PUT", path + "/feed", user, body={"minimum": -1}).status_code, 422)
        self.assertEqual(self.request("GET", path, telegram_header(79)).json(), {})
        self.assertEqual(self.request("GET", path, user).json(), {"feed": feed, "saved": saved})
        visit = self.request("POST", "/app/api/visit", user, visit_id=str(uuid4()), q=feed["q"], source=feed["source"]).json()
        self.assertIsNone(visit["previous_id"])
        self.assertIn(self.order_id, [order["id"] for order in visit["orders"]])
        self.assertTrue(all(order["source"] == "Kwork" for order in visit["orders"]))

    def test_multiple_sources_are_saved_and_used_on_reopen(self):
        user = telegram_header(89)
        save_orders([("FL.ru заказ", "https://www.fl.ru/projects/49001/flru.html", "600 ₽")], self.database)
        expected = ["kwork", "flru"]
        filters = "/app/api/filters"
        result = self.request("PUT", filters + "/feed", user, body={"sources": expected})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(self.request("GET", filters, user).json()["feed"]["sources"], expected)
        query = {"source": expected}
        self.assertEqual({row["source"] for row in self.request("GET", "/app/api/orders", user, **query).json()}, {"Kwork", "FL.ru"})
        reopened = self.request("POST", "/app/api/visit", user, visit_id=str(uuid4()), **query).json()
        self.assertEqual({row["source"] for row in reopened["orders"]}, {"Kwork", "FL.ru"})
        self.assertEqual(self.request("GET", "/app/api/orders", user, source=["invalid"]).status_code, 422)

    def test_hidden_orders_are_personal_and_restorable(self):
        orders = "/app/api/orders"
        visibility = f"/app/api/hidden/{self.order_id}"
        user = telegram_header(81)
        other = telegram_header(82)
        self.assertEqual(self.request("POST", visibility, hidden=True).status_code, 401)
        self.assertEqual(self.request("POST", "/app/api/hidden/99999", user, hidden=True).status_code, 404)
        set_favorite(81, self.order_id, True, self.database)
        for _ in range(2):
            self.assertEqual(self.request("POST", visibility, user, hidden=True).json(), {"hidden": True})
        self.assertNotIn(self.order_id, [order["id"] for order in self.request("GET", orders, user).json()])
        visit = self.request("POST", "/app/api/visit", user, visit_id=str(uuid4())).json()
        self.assertNotIn(self.order_id, [order["id"] for order in visit["orders"]])
        self.assertIn(self.order_id, [order["id"] for order in self.request("GET", orders, other).json()])
        self.assertEqual(self.request("GET", orders, other, hidden=True).json(), [])
        hidden = self.request("GET", orders, user, hidden=True).json()
        self.assertEqual([order["id"] for order in hidden], [self.order_id])
        self.assertTrue(hidden[0]["is_favorite"])
        self.assertEqual([order["id"] for order in self.request("GET", orders, user, saved=True).json()], [self.order_id])
        self.assertEqual(self.request("POST", visibility, user, hidden=False).json(), {"hidden": False})
        self.assertEqual(self.request("GET", orders, user, hidden=True).json(), [])
        self.assertIn(self.order_id, [order["id"] for order in self.request("GET", orders, user).json()])

    def test_response_marks_are_personal_and_visible_in_orders(self):
        path = f"/app/api/responses/{self.order_id}"
        orders = "/app/api/orders"
        user = telegram_header(83)
        other = telegram_header(84)
        set_favorite(83, self.order_id, True, self.database)
        self.assertEqual(self.request("POST", path, responded=True).status_code, 401)
        self.assertEqual(self.request("POST", "/app/api/responses/99999", user, responded=True).status_code, 404)
        for _ in range(2):
            self.assertEqual(self.request("POST", path, user, responded=True).json(), {"responded": True})
        visit = self.request("POST", "/app/api/visit", user, visit_id=str(uuid4()), q="python").json()
        self.assertTrue(next(row["responded"] for row in visit["orders"] if row["id"] == self.order_id))
        self.assertTrue(self.request("GET", orders, user, saved=True).json()[0]["responded"])
        other_orders = self.request("GET", orders, other, q="python").json()
        self.assertFalse(next(row["responded"] for row in other_orders if row["id"] == self.order_id))
        self.assertEqual(self.request("POST", path, user, responded=False).json(), {"responded": False})
        self.assertFalse(self.request("GET", orders, user, saved=True).json()[0]["responded"])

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
