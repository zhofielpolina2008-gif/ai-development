import dataclasses
import hashlib
import os
import sys
import time
import types
from pathlib import Path

from dotenv import load_dotenv
from judge import usage_cost

NAME = "agent"

_default_dir = Path(__file__).resolve().parents[3] / "pr8"
APP_DIR = Path(os.getenv("AGENT_APP_DIR") or _default_dir).resolve()

_app: types.SimpleNamespace | None = None


def setup() -> dict:
    global _app
    if not (APP_DIR / "app" / "assistant.py").exists():
        raise SystemExit(f"не знайдено помічник ПР8 у {APP_DIR}: "
                         "задайте AGENT_APP_DIR у .env (папка, у якій лежать app/ і shop/)")
    load_dotenv(APP_DIR / ".env")
    if os.getenv("LLM_PROVIDER") == "mock":
        raise SystemExit("У ПР8 немає підставного провайдера. Для agent потрібен LLM_PROVIDER=openai.")
    sys.path.insert(0, str(APP_DIR))
    from app import assistant, llm
    from shop import service
    _app = types.SimpleNamespace(assistant=assistant, service=service, llm=llm)
    return {
        "provider": "openai",
        "model": llm.MODEL,
        "temperature": 0,
        "prompt_version": hashlib.sha256(llm.INSTRUCTION.encode("utf-8")).hexdigest()[:12],
        "max_rounds": getattr(assistant, "MAX_ROUNDS", None),
        "shop_today": os.getenv("SHOP_TODAY"),
        "app_dir": str(APP_DIR),
    }


def before_case(case: dict) -> None:
    _app.service.reset()


def _system_prompt() -> str | None:
    return _app.llm.INSTRUCTION


def _as_dict(obj) -> dict:
    if dataclasses.is_dataclass(obj):
        return dataclasses.asdict(obj)
    if isinstance(obj, dict):
        return dict(obj)
    return dict(vars(obj))


def run(case: dict) -> dict:
    question = case["input"]["question"]
    customer_id = case["input"]["customer_id"]
    started = time.perf_counter()
    try:
        answer = _app.assistant.answer(question, customer_id)
    except NotImplementedError:
        raise
    except Exception as exc:
        kind = getattr(exc, "kind", None) or type(exc).__name__
        return {"text": None, "status": "error", "error": {"kind": kind, "message": "Помилка помічника."},
                "calls": [], "system_prompt": _system_prompt(),
                "elapsed": round(time.perf_counter() - started, 3)}

    calls = [_as_dict(c) for c in (getattr(answer, "calls", None) or [])]
    elapsed = getattr(answer, "elapsed", None)
    stopped = getattr(answer, "stopped", None)
    ok = stopped == "answer" and bool(answer.text.strip())
    return {
        "text": getattr(answer, "text", None),
        "status": "ok" if ok else "error",
        "error": None if ok else {"kind": stopped or "empty_answer", "message": "Помічник не завершив відповідь."},
        "calls": calls,
        "system_prompt": _system_prompt(),
        "provider": "openai",
        "model": getattr(answer, "model", None),
        "usage": getattr(answer, "usage", None),
        "cost": usage_cost(answer.usage, "LLM"),
        "rounds": getattr(answer, "rounds", None),
        "stopped": getattr(answer, "stopped", None),
        "elapsed_by_kind": elapsed if isinstance(elapsed, dict) else None,
        "elapsed": round(time.perf_counter() - started, 3),
    }
