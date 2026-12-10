import math
import os

from dotenv import load_dotenv

load_dotenv()

PRICE_INPUT = float(os.getenv("LLM_PRICE_INPUT_PER_1M", "0.30"))
PRICE_OUTPUT = float(os.getenv("LLM_PRICE_OUTPUT_PER_1M", "2.50"))
_cached = os.getenv("LLM_PRICE_CACHED_INPUT_PER_1M", "")
PRICE_CACHED_INPUT = float(_cached) if _cached else PRICE_INPUT * 0.25
MOCK_BILLABLE = os.getenv("MOCK_BILLABLE", "1") == "1"


def settings() -> dict:
    return {
        "input_per_1m": PRICE_INPUT,
        "output_per_1m": PRICE_OUTPUT,
        "cached_input_per_1m": PRICE_CACHED_INPUT,
        "mock_billable": MOCK_BILLABLE,
        "currency": "USD",
    }


def guessed_tokens(text: str) -> int:
    return math.ceil(len(text.encode("utf-8")) / 4)


def normalize_usage(messages: list[dict], text: str, usage: dict | None) -> tuple[dict, bool]:
    usage = usage or {}
    incoming = usage.get("prompt_tokens")
    outgoing = usage.get("completion_tokens")
    estimated = incoming is None or outgoing is None
    if incoming is None:
        incoming = sum(guessed_tokens(m["content"]) + 4 for m in messages)
    if outgoing is None:
        outgoing = guessed_tokens(text)
    cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
    cached = max(0, min(int(cached), incoming))
    return {
        "prompt_tokens": incoming, "completion_tokens": outgoing,
        "total_tokens": incoming + outgoing,
        "prompt_tokens_details": {"cached_tokens": cached},
    }, estimated


def estimate(usage: dict, provider: str) -> float:
    if provider == "mock" and not MOCK_BILLABLE:
        return 0.0
    incoming = usage["prompt_tokens"]
    outgoing = usage["completion_tokens"]
    cached = usage["prompt_tokens_details"]["cached_tokens"]
    return round(((incoming - cached) * PRICE_INPUT + cached * PRICE_CACHED_INPUT
                  + outgoing * PRICE_OUTPUT) / 1_000_000, 12)


def expected_cost(messages: list[dict], max_tokens: int, provider: str) -> float:
    incoming = sum(len(m["content"].encode("utf-8")) + 12 for m in messages)
    usage = {
        "prompt_tokens": incoming, "completion_tokens": max_tokens,
        "prompt_tokens_details": {"cached_tokens": 0},
    }
    return estimate(usage, provider)
