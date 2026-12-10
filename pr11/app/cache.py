import hashlib
import json
import os
import time
from dataclasses import asdict
from pathlib import Path

from dotenv import load_dotenv

from .providers.base import Request, Result

load_dotenv()

ENABLED = os.getenv("CACHE_ENABLED", "1") == "1"
TTL_SECONDS = float(os.getenv("CACHE_TTL_SECONDS", "3600"))
MAX_ENTRIES = int(os.getenv("CACHE_MAX_ENTRIES", "500"))
CACHE_FILE = os.getenv("CACHE_FILE", "state/cache.json")

_entries: dict = {}
_counts = {"hits": 0, "misses": 0, "bypassed": 0}
if CACHE_FILE and Path(CACHE_FILE).is_file():
    try:
        _entries = json.loads(Path(CACHE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _entries = {}


def settings() -> dict:
    return {"enabled": ENABLED, "ttl_seconds": TTL_SECONDS,
            "max_entries": MAX_ENTRIES, "file": CACHE_FILE or None}


def make_key(request: Request, provider: str, model: str) -> str:
    data = {
        "provider": provider, "model": model,
        "prompt_version": request.metadata["prompt_version"],
        "messages": request.messages, "temperature": request.temperature,
        "max_tokens": request.max_tokens,
    }
    if provider == "mock":
        data["mock_reply_hash"] = request.metadata.get("mock_reply_hash")
    else:
        data["base_url"] = os.getenv("LLM_BASE_URL", "")
    encoded = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _prune() -> None:
    now = time.time()
    for key, entry in list(_entries.items()):
        if entry["created"] + TTL_SECONDS <= now:
            del _entries[key]
    if len(_entries) > MAX_ENTRIES:
        ordered = sorted(_entries, key=lambda key: _entries[key]["created"])
        for key in ordered[:len(_entries) - MAX_ENTRIES]:
            del _entries[key]


def _save() -> None:
    if not CACHE_FILE:
        return
    path = Path(CACHE_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(_entries, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)


def get(key: str, fresh: bool = False) -> tuple[Result | None, str]:
    if not ENABLED:
        return None, "disabled"
    if fresh:
        _counts["bypassed"] += 1
        return None, "bypass"
    _prune()
    entry = _entries.get(key)
    if entry is None:
        _counts["misses"] += 1
        return None, "miss"
    _counts["hits"] += 1
    return Result(**entry["result"]), "hit"


def put(key: str, result: Result) -> None:
    if ENABLED:
        _entries[key] = {"created": time.time(), "result": asdict(result)}
        _prune()
        _save()


def stats() -> dict:
    _prune()
    return {**_counts, "entries": len(_entries), "enabled": ENABLED}
