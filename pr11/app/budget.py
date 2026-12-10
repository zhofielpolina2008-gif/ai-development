import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock

from dotenv import load_dotenv

load_dotenv()

DAILY_USD = float(os.getenv("BUDGET_DAILY_USD", "1.00"))
WARN_AT = float(os.getenv("BUDGET_WARN_AT", "0.8"))
BUDGET_FILE = Path(os.getenv("BUDGET_FILE", "state/budget.json"))
_lock = Lock()
_reservations: dict[str, float] = {}


class BudgetExceeded(Exception):
    def __init__(self, spent: float, limit: float, resets_at: str) -> None:
        super().__init__(f"Недостатньо денного бюджету ({spent:.6f} / {limit:.6f} $). "
                         f"Ліміт відновиться {resets_at}.")
        self.spent = spent
        self.limit = limit
        self.resets_at = resets_at


def settings() -> dict:
    return {"daily_usd": DAILY_USD, "warn_at": WARN_AT, "file": BUDGET_FILE.as_posix()}


def _day() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _resets_at(day: str) -> str:
    return (datetime.fromisoformat(day).replace(tzinfo=timezone.utc) + timedelta(days=1)).isoformat()


def _read(day: str) -> float:
    if not BUDGET_FILE.exists():
        return 0.0
    data = json.loads(BUDGET_FILE.read_text(encoding="utf-8"))
    return float(data["spent"]) if data["day"] == day else 0.0


def _write(day: str, spent: float) -> None:
    BUDGET_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary = BUDGET_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps({"day": day, "spent": round(spent, 12)}), encoding="utf-8")
    os.replace(temporary, BUDGET_FILE)


def check(expected_cost: float) -> str:
    with _lock:
        day = _day()
        committed = _read(day)
        if expected_cost > 0 and committed + expected_cost > DAILY_USD + 1e-12:
            raise BudgetExceeded(committed, DAILY_USD, _resets_at(day))
        if expected_cost:
            _write(day, committed + expected_cost)
            _reservations[day] = _reservations.get(day, 0.0) + expected_cost
        return day


def record(day: str, reserved: float, cost: float) -> dict | None:
    with _lock:
        _reservations[day] = max(0.0, _reservations.get(day, 0.0) - reserved)
        if day != _day():
            return
        committed = _read(day)
        updated = max(0.0, committed - reserved + cost)
        _write(day, updated)
        spent = max(0.0, updated - _reservations[day])
        return {"spent": round(spent, 12), "limit": DAILY_USD,
                "warning": spent >= DAILY_USD * WARN_AT}


def status() -> dict:
    with _lock:
        day = _day()
        committed = _read(day)
        reserved = _reservations.get(day, 0.0)
        spent = max(0.0, committed - reserved)
        return {
            "day": day, "spent": round(spent, 12), "limit": DAILY_USD,
            "reserved": round(reserved, 12), "remaining": round(max(0.0, DAILY_USD - committed), 12),
            "warning": spent >= DAILY_USD * WARN_AT, "exceeded": committed >= DAILY_USD,
            "resets_at": _resets_at(day),
        }
