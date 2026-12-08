
import os
from collections import deque
from math import ceil
from time import monotonic

from dotenv import load_dotenv

load_dotenv()

PER_MINUTE = max(1, int(os.getenv("RATE_LIMIT_PER_MINUTE", "10")))
WINDOW = 60
_requests: dict[str, deque[float]] = {}


class RateLimited(Exception):
    def __init__(self, retry_after: int) -> None:
        self.retry_after = retry_after


def settings() -> dict:
    return {"per_minute": PER_MINUTE}


def acquire(client: str) -> None:
    now = monotonic()
    for name, times in list(_requests.items()):
        while times and times[0] <= now - WINDOW:
            times.popleft()
        if not times:
            del _requests[name]

    times = _requests.setdefault(client, deque())
    if len(times) >= PER_MINUTE:
        raise RateLimited(max(1, ceil(times[0] + WINDOW - now)))
    times.append(now)
