import shutil
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from database.backup import check_backup, make_backup
from database.storage import (
    favorite_urls, get_notification_settings, notification_urls, prepare_notifications,
    read_orders, save_orders, set_favorite, set_notification_filters,
)

class BackupTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.database = self.directory / "orders.sqlite3"

    def create_database(self):
        save_orders([("Python", "https://kwork.ru/projects/1", "500 ₽")], self.database)
        set_favorite(42, 1, True, self.database)
        prepare_notifications(42, self.database)
        set_notification_filters(42, source="kwork", keywords="Python", database=self.database)

    def test_first_run_does_not_create_an_empty_database_or_backup(self):
        self.assertIsNone(make_backup(self.database))
        self.assertFalse(self.database.exists())
        self.assertFalse((self.directory / "backups").exists())

    def test_backup_can_be_restored_with_orders_settings_and_history(self):
        self.create_database()
        copy = make_backup(self.database)
        check_backup(copy)
        restored = self.directory / "restored.sqlite3"
        shutil.copyfile(copy, restored)
        self.assertEqual(read_orders(restored), read_orders(self.database))
        self.assertEqual(favorite_urls(42, restored), favorite_urls(42, self.database))
        self.assertEqual(notification_urls(42, restored), notification_urls(42, self.database))
        self.assertEqual(get_notification_settings(42, restored), get_notification_settings(42, self.database))
        save_orders([("Новый", "https://kwork.ru/projects/2", None)], self.database)
        self.assertEqual(len(read_orders(restored)), 1)

    def test_only_seven_managed_copies_are_kept(self):
        self.create_database()
        folder = self.directory / "backups"
        folder.mkdir()
        unrelated = folder / "orders-important.sqlite3"
        unrelated.write_text("Do not delete", encoding="utf-8")
        for number in range(9):
            connection = sqlite3.connect(self.database)
            connection.execute("UPDATE orders SET title = ?", (str(number),))
            connection.commit()
            connection.close()
            latest = make_backup(self.database)
        managed = sorted(folder.glob("orders-20*.sqlite3"))
        self.assertEqual(len(managed), 7)
        self.assertIn(latest, managed)
        self.assertEqual(read_orders(latest)[0]["title"], "8")
        self.assertEqual(read_orders(managed[0])[0]["title"], "2")
        self.assertTrue(unrelated.exists())

    def test_failed_copy_preserves_old_backups_and_removes_partial_file(self):
        self.create_database()
        original = make_backup(self.database)
        with patch("database.backup.check_backup", side_effect=sqlite3.DatabaseError("Проверка не прошла")):
            with self.assertRaises(sqlite3.DatabaseError):
                make_backup(self.database)
        self.assertTrue(original.exists())
        self.assertEqual(list(original.parent.glob("*.partial")), [])
        self.assertEqual(list(original.parent.glob("*.sqlite3")), [original])

    def test_corrupted_database_is_rejected(self):
        self.database.write_bytes(b"not a SQLite database")
        with self.assertRaises(sqlite3.DatabaseError):
            make_backup(self.database)
        self.assertEqual(list((self.directory / "backups").iterdir()), [])

    def test_timeout_preserves_old_copies(self):
        self.create_database()
        original = make_backup(self.database)
        with patch("database.backup.monotonic", side_effect=[0, 21]):
            with self.assertRaises(TimeoutError):
                make_backup(self.database)
        self.assertTrue(original.exists())
        self.assertEqual(list(original.parent.glob("*.partial")), [])

    def test_live_wal_backup_contains_only_committed_data(self):
        self.create_database()
        writer = sqlite3.connect(self.database)
        try:
            writer.execute("PRAGMA journal_mode=WAL")
            writer.execute("UPDATE orders SET title = 'Сохранено'")
            writer.commit()
            writer.execute("UPDATE orders SET title = 'Не сохранено'")
            copy = make_backup(self.database)
            self.assertEqual(read_orders(copy)[0]["title"], "Сохранено")
            writer.rollback()
            self.assertEqual(writer.execute("SELECT title FROM orders").fetchone()[0], "Сохранено")
        finally:
            writer.close()
if __name__ == "__main__":
    unittest.main()