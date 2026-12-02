import os
import re
import socket
import sqlite3
import subprocess
import sys
import traceback
from pathlib import Path
from threading import Thread
from time import monotonic, sleep
from urllib.parse import urlsplit
import requests
from database.backup import make_backup
from scripts.run_logs import close_logger, copy_output, hide_secrets, make_logger
from settings.config import (
    API_HOST, get_api_port, get_api_url, get_bot_token,
    get_chat_id, get_collect_interval,
)

PROJECT = Path(__file__).resolve().parents[1]

def check_settings():
    port = get_api_port()
    address = urlsplit(get_api_url())
    if (address.scheme != "http" or address.hostname not in (API_HOST, "localhost")
            or (address.port or 80) != port or address.path
            or address.username is not None or address.password is not None):
        raise ValueError("Убери API_URL из .env перед запуском run.py. Для местного адреса используется API_PORT.")
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", get_bot_token()):
        raise ValueError("Укажи BOT_TOKEN в .env.")
    get_chat_id()
    get_collect_interval()
    with socket.socket() as connection:
        try:
            connection.bind((API_HOST, port))
        except OSError:
            raise ValueError(
                f"Порт {port} занят. Если api.py уже запущен, останови его через Ctrl+C. "
                "Или выбери другой API_PORT в .env."
            ) from None
    return f"http://{API_HOST}:{port}"

def start_process(module):
    environment = os.environ.copy()
    environment["PYTHONUNBUFFERED"] = "1"
    name = module.rsplit(".", 1)[-1]
    logger = make_logger(PROJECT / "logs", name)
    try:
        process = subprocess.Popen(
            [sys.executable, "-X", "utf8", "-m", module],
            cwd=PROJECT, env=environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace",
        )
    except BaseException:
        close_logger(logger)
        raise
    process.output_thread = Thread(target=copy_output, args=(process, logger, name, get_bot_token()), daemon=True)
    try:
        process.output_thread.start()
    except BaseException:
        process.terminate()
        process.wait()
        process.stdout.close()
        close_logger(logger)
        raise
    return process

def wait_for_api(process, address):
    deadline = monotonic() + 30
    with requests.Session() as session:
        session.trust_env = False
        while monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError("API не запустился. Посмотри ошибку выше.")
            try:
                response = session.get(address + "/orders", params={"limit": 1}, timeout=1)
                if response.status_code == 200 and isinstance(response.json(), list):
                    return
            except (requests.RequestException, ValueError):
                pass
            sleep(0.2)
    raise RuntimeError("API не ответил за 30 секунд. Проверь сообщения выше и доступ к базе.")

def watch_processes(processes):
    while True:
        for name, process in processes:
            code = process.poll()
            if code is not None:
                raise RuntimeError(
                    f"{name} завершился (код {code}). Проверь сообщения выше. "
                    "Общий запуск будет остановлен."
                )
        sleep(0.5)

def stop_processes(processes):
    for name, process in reversed(processes):
        if process.poll() is None:
            process.terminate()
    for name, process in reversed(processes):
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        reader = getattr(process, "output_thread", None)
        if reader is not None:
            reader.join(timeout=5)

def report(text, logger=None):
    text = hide_secrets(text, get_bot_token())
    if logger is not None:
        logger.info(text)
    print(text, flush=True)

def main():
    processes = []
    logger = None
    try:
        logger = make_logger(PROJECT / "logs", "run")
        address = check_settings()
        report("Сохраняю копию базы...", logger)
        backup = make_backup(PROJECT / "orders.sqlite3")
        report("Резервная копия: " + str(backup) if backup else "Базы пока нет. Она создастся при первом сборе.", logger)
        report("Запускаю API...", logger)
        api = start_process("web.api")
        processes.append(("API", api))
        wait_for_api(api, address)
        report(f"API готов. Список заказов: {address}/", logger)
        processes.append(("Бот", start_process("telegram_bot.bot")))
        processes.append(("Автосбор", start_process("collector.worker")))
        report("Парсер запущен. Открой бота в Telegram. Чтобы остановить программу, нажми Ctrl+C.", logger)
        watch_processes(processes)
    except KeyboardInterrupt:
        report("\nОстанавливаю проект...", logger)
    except (ValueError, RuntimeError, OSError, sqlite3.Error) as error:
        report(str(error), logger)
        return 1
    except Exception:
        if logger is not None:
            logger.error(hide_secrets(traceback.format_exc(), get_bot_token()))
        report("Неожиданная ошибка запуска. Подробности в logs/run.log.", logger)
        return 1
    finally:
        stop_processes(processes)
        if processes:
            report("Парсер остановлен.", logger)
        if logger is not None:
            close_logger(logger)
    return 0
if __name__ == "__main__":
    sys.exit(main())
