import contextvars
import datetime
import hashlib
import json
import logging
import os
import sys
import traceback
import uuid
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

LOG_FILE = Path(os.getenv("LOG_FILE", "logs/app.jsonl"))
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
request_id_var = contextvars.ContextVar("request_id", default=None)
_STANDARD = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime"}


def new_request_id() -> str:
    return uuid.uuid4().hex


def client_id(client: str) -> str:
    return hashlib.sha256(client.encode("utf-8")).hexdigest()[:16]


def settings() -> dict:
    return {"log_file": LOG_FILE.as_posix(), "log_level": LOG_LEVEL}


def exception_fields(error: Exception) -> dict:
    frames = traceback.extract_tb(error.__traceback__)
    return {"exception_type": type(error).__name__,
            "stack": [{"file": Path(f.filename).name, "line": f.lineno, "function": f.name}
                      for f in frames]}


def _extra(record: logging.LogRecord) -> dict:
    return {k: v for k, v in record.__dict__.items()
            if k not in _STANDARD and not k.startswith("_")}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data = {
            "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname, "logger": record.name, "event": record.getMessage(),
        }
        extra = _extra(record)
        request_id = extra.pop("request_id", None) or request_id_var.get()
        if request_id:
            data["request_id"] = request_id
        data.update(extra)
        return json.dumps(data, ensure_ascii=False, default=str)


def setup() -> None:
    logger = logging.getLogger("app")
    if logger.handlers:
        return
    logger.setLevel(LOG_LEVEL)
    logger.propagate = False
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    file_handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
    file_handler.setFormatter(JsonFormatter())
    logger.addHandler(file_handler)
    console = logging.StreamHandler(sys.stderr)
    console.setFormatter(JsonFormatter())
    logger.addHandler(console)
    logging.getLogger("uvicorn.access").disabled = True
