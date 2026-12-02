import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

def hide_secrets(text, token=""):
    if token:
        text = text.replace(token, "[токен скрыт]")
    return re.sub(r"(?:bot)?[0-9]{6,}:[A-Za-z0-9_-]{20,}", "[токен скрыт]", text)

def make_logger(directory, name):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    logger = logging.Logger(name)
    handler = RotatingFileHandler(directory / f"{name}.log", maxBytes=1024 * 1024, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s", datefmt="%Y-%m-%d %H:%M:%S %z"))
    logger.addHandler(handler)
    return logger

def close_logger(logger):
    for handler in list(logger.handlers):
        handler.close()
        logger.removeHandler(handler)

def copy_output(process, logger, name, token):
    try:
        for line in process.stdout:
            text = hide_secrets(line.rstrip("\r\n"), token)
            logger.info(text)
            print(f"[{name}] {text}", flush=True)
    finally:
        process.stdout.close()
        close_logger(logger)