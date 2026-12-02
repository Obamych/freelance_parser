import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic
from database.storage import DATABASE

def check_backup(path):
    connection = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        if connection.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise sqlite3.DatabaseError("Копия базы повреждена.")
    finally:
        connection.close()

def make_backup(database=DATABASE, directory=None, keep=7):
    database = Path(database)
    if not database.exists():
        return None
    if keep < 1:
        raise ValueError("Нужно хранить хотя бы одну резервную копию.")
    directory = Path(directory) if directory is not None else database.parent / "backups"
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    destination = directory / f"orders-{stamp}.sqlite3"
    temporary = destination.with_suffix(".partial")
    deadline = monotonic() + 20
    def progress(status, remaining, total):
        if monotonic() > deadline:
            raise TimeoutError("Не удалось скопировать базу за 20 секунд. Проверь, не занята ли база.")
    try:
        source = sqlite3.connect(database.resolve().as_uri() + "?mode=rw", uri=True)
        try:
            target = sqlite3.connect(temporary)
            try:
                source.backup(target, pages=256, progress=progress, sleep=0.1)
            finally:
                target.close()
        finally:
            source.close()
        check_backup(temporary)
        temporary.replace(destination)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    copies = sorted((path for path in directory.glob("orders-*.sqlite3")
        if re.fullmatch(r"orders-[0-9]{8}-[0-9]{6}-[0-9]{6}\.sqlite3", path.name)
        and not path.is_symlink() and path.is_file() and path.resolve().parent == directory.resolve()
        and path.resolve() != database.resolve()), reverse=True)
    for old in copies[keep:]:
        old.unlink(missing_ok=True)
    return destination
if __name__ == "__main__":
    try:
        result = make_backup()
        print("Резервная копия:", result if result else "Базы пока нет, копировать нечего.")
    except (OSError, sqlite3.Error, ValueError) as error:
        print("Не удалось создать копию:", error)
        raise SystemExit(1)
