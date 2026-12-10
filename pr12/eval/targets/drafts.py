import asyncio
import logging
import os
import sys
import time
import types
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv

NAME = "drafts"

_default_dir = Path(__file__).resolve().parents[3] / "pr11"
APP_DIR = Path(os.getenv("DRAFTS_APP_DIR") or _default_dir).resolve()
USE_CACHE = os.getenv("EVAL_USE_CACHE", "0") == "1"

_app: types.SimpleNamespace | None = None


def setup() -> dict:
    global _app
    if not (APP_DIR / "app" / "drafting.py").exists():
        raise SystemExit(f"не знайдено застосунок ПР11 у {APP_DIR}: "
                         "задайте DRAFTS_APP_DIR у .env (папка, у якій лежить app/)")
    load_dotenv(APP_DIR / ".env")
    sys.path.insert(0, str(APP_DIR))
    from app import drafting, gateway, samples, telemetry
    from app.providers.base import ProviderError
    telemetry.setup()
    logger = logging.getLogger("app")
    for handler in list(logger.handlers):
        if isinstance(handler, logging.StreamHandler) and not isinstance(handler, logging.FileHandler):
            logger.removeHandler(handler)
    _app = types.SimpleNamespace(drafting=drafting, gateway=gateway, samples=samples,
                                 telemetry=telemetry, ProviderError=ProviderError)

    config = gateway.settings()
    if config["provider"] == "mock":
        config["model"] = "mock-1"
    config["prompt_version"] = getattr(drafting, "PROMPT_VERSION", None)
    config["temperature"] = float(os.getenv("LLM_TEMPERATURE", "0.3"))
    config["max_tokens"] = int(os.getenv("LLM_MAX_TOKENS", "600"))
    config["app_dir"] = str(APP_DIR)
    config["use_cache"] = USE_CACHE
    return config


def before_case(case: dict) -> None:
    sample = case["input"]
    registry = getattr(_app.samples, "_by_id", None)
    if isinstance(registry, dict) and sample.get("id"):
        registry[sample["id"]] = sample


def _error(kind: str, message: str, started: float, **extra) -> dict:
    return {"text": None, "status": "error", "error": {"kind": kind, "message": message},
            "calls": [], "elapsed": round(time.perf_counter() - started, 3), **extra}


def run(case: dict) -> dict:
    sample = dict(case["input"])
    started = time.perf_counter()

    try:
        request = _app.drafting.build_request(sample)
    except NotImplementedError:
        raise
    except (KeyError, TypeError, ValueError):
        return _error("invalid_input", "Некоректні дані звернення.", started)

    metadata = dict(getattr(request, "metadata", {}) or {})
    metadata.setdefault("request_id", sample.get("id"))
    metadata["fresh"] = not USE_CACHE
    metadata["eval"] = True
    metadata["trace_id"] = uuid4().hex
    metadata["draft_id"] = uuid4().hex
    metadata["client"] = _app.telemetry.client_id(str(sample.get("customer_id", "eval")))
    request.metadata = metadata

    system_prompt = next((m.get("content") for m in request.messages
                          if isinstance(m, dict) and m.get("role") == "system"), None)
    pieces: list[str] = []
    statuses: list[dict] = []
    usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    cost = 0.0
    estimated = False
    attempts = 0

    def record_attempt(data: dict) -> None:
        nonlocal cost, estimated, attempts
        for key in usage:
            usage[key] += data["usage"][key]
        cost += data["cost"]
        estimated = estimated or data["cost_estimated"]
        attempts += 1

    try:
        result = asyncio.run(_app.gateway.generate(request, pieces.append, statuses.append,
                                                  record_attempt))
    except _app.ProviderError as exc:
        return _error(exc.kind, exc.message, started, system_prompt=system_prompt,
                      usage=usage if attempts else None, cost=round(cost, 12),
                      cost_estimated=estimated, attempts=attempts, statuses=statuses,
                      provider=_app.gateway.PROVIDER, model=_app.gateway.MODEL)

    text = getattr(result, "text", None) or "".join(pieces)
    try:
        warnings = list(_app.drafting.check(text, sample) or [])
    except NotImplementedError:
        warnings = []

    return {
        "text": text,
        "status": "ok",
        "error": None,
        "calls": [],
        "system_prompt": system_prompt,
        "provider": getattr(result, "provider", None),
        "model": getattr(result, "model", None),
        "usage": result.usage if result.cached else usage,
        "cost": round(cost, 12),
        "cost_estimated": estimated,
        "cached": getattr(result, "cached", False),
        "fallback": any(s.get("fallback") for s in statuses if isinstance(s, dict)),
        "attempts": attempts,
        "warnings": warnings,
        "elapsed": round(time.perf_counter() - started, 3),
    }
