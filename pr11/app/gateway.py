import asyncio
import logging
import os
import random
from collections.abc import Callable
from contextlib import aclosing
from time import perf_counter

from dotenv import load_dotenv

from . import budget, cache, costs
from .providers.base import Provider, ProviderError, Request, Result

load_dotenv()

PROVIDER = os.getenv("LLM_PROVIDER", "openai")
FALLBACK = os.getenv("LLM_FALLBACK", "none")
MODEL = os.getenv("LLM_MODEL")
TIMEOUT = float(os.getenv("LLM_TIMEOUT", "20"))
IDLE_TIMEOUT = float(os.getenv("LLM_IDLE_TIMEOUT", "8"))
TOTAL_TIMEOUT = float(os.getenv("LLM_TOTAL_TIMEOUT", "45"))
MAX_ATTEMPTS = max(1, int(os.getenv("LLM_MAX_ATTEMPTS", "3")))
BACKOFF_BASE = float(os.getenv("LLM_BACKOFF_BASE", "0.5"))
BACKOFF_MAX = float(os.getenv("LLM_BACKOFF_MAX", "8"))
MAX_CONCURRENT = max(1, int(os.getenv("LLM_MAX_CONCURRENT", "2")))

_slots = asyncio.Semaphore(MAX_CONCURRENT)
log = logging.getLogger("app.gateway")
TEMPORARY = {"timeout", "idle_timeout", "rate_limit", "unavailable"}


def settings() -> dict:
    return {
        "provider": PROVIDER, "fallback": FALLBACK, "model": MODEL,
        "timeout": TIMEOUT, "idle_timeout": IDLE_TIMEOUT, "total_timeout": TOTAL_TIMEOUT,
        "max_attempts": MAX_ATTEMPTS, "max_concurrent": MAX_CONCURRENT,
    }


def make_provider(name: str, request: Request, *, fallback: bool = False) -> Provider:
    if name == "mock":
        from .providers.mock import MockProvider

        return MockProvider(TIMEOUT, simulate_failures=not fallback)

    from .providers.openai_compat import OpenAICompatProvider

    model = (request.model or MODEL) if name == "openai" else name
    return OpenAICompatProvider(
        os.getenv("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/"),
        os.getenv("LLM_API_KEY", ""), model or "", TIMEOUT,
    )


def fields(request: Request) -> dict:
    return {
        "request_id": request.metadata["trace_id"],
        "draft_id": request.metadata["draft_id"],
        "client": request.metadata["client"],
        "prompt_version": request.metadata["prompt_version"],
        "key": request.metadata["cache_key"],
    }


async def _attempt(provider: Provider, request: Request, on_delta: Callable[[str], None],
                   metrics: dict) -> Result:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + TIMEOUT
    idle_deadline = deadline
    async with aclosing(provider.stream(request)) as chunks:
        while True:
            remaining = min(deadline, idle_deadline) - loop.time()
            try:
                chunk = await asyncio.wait_for(chunks.__anext__(), remaining)
            except StopAsyncIteration:
                break
            except asyncio.TimeoutError:
                if idle_deadline < deadline:
                    raise ProviderError("idle_timeout", "Давно не надходили фрагменти.",
                                        retryable=True) from None
                raise ProviderError("timeout", "Вичерпано час на одну спробу.",
                                    retryable=True) from None
            if chunk.model:
                metrics["model"] = chunk.model
            if chunk.usage is not None:
                metrics["usage"] = chunk.usage
            if chunk.finish_reason:
                metrics["finish_reason"] = chunk.finish_reason
            if chunk.text:
                idle_deadline = loop.time() + IDLE_TIMEOUT
                if metrics["first_token"] is None:
                    metrics["first_token"] = perf_counter() - metrics["started"]
                metrics["text"].append(chunk.text)
                on_delta(chunk.text)
    full_text = "".join(metrics["text"])
    if not full_text.strip():
        raise ProviderError("unavailable", "Провайдер повернув порожню чернетку.", retryable=True)
    return Result(full_text, provider.name, metrics["model"], metrics["usage"],
                  metrics["finish_reason"], perf_counter() - metrics["started"])


async def _run(provider: Provider, request: Request, number: int, fallback: bool,
               on_delta: Callable[[str], None], on_status: Callable[[dict], None],
               on_attempt: Callable[[dict], None]) -> Result:
    queued = perf_counter()
    if _slots.locked():
        on_status({"status": "queued", "detail": "Очікування вільного місця."})
    async with _slots:
        queue_time = perf_counter() - queued
        reserved = costs.expected_cost(request.messages, request.max_tokens, provider.name)
        try:
            day = budget.check(reserved)
        except budget.BudgetExceeded as error:
            log.warning("budget.denied", extra={**fields(request), "attempt": number,
                                               "provider": provider.name, "model": provider.model,
                                               "spent": error.spent, "limit": error.limit,
                                               "resets_at": error.resets_at})
            raise ProviderError("budget", str(error), resets_at=error.resets_at) from None

        common = {**fields(request), "attempt": number, "provider": provider.name,
                  "model": provider.model, "fallback": fallback, "queue": round(queue_time, 4),
                  "input_chars": sum(len(m["content"]) for m in request.messages)}
        log.info("llm.start", extra=common)
        on_status({"status": "running", "attempt": number, "provider": provider.name,
                   "model": provider.model, "fallback": fallback, "reset_text": True})
        metrics = {"started": perf_counter(), "text": [], "first_token": None,
                   "usage": None, "model": provider.model, "finish_reason": None}
        outcome = "failed"
        kind = "unknown"
        result = None
        try:
            result = await _attempt(provider, request, on_delta, metrics)
            outcome, kind = "done", None
            return result
        except ProviderError as error:
            kind = error.kind
            on_status({"status": "running", "failure": error.kind,
                       "retry_after": error.retry_after, "detail": error.message})
            raise
        except asyncio.CancelledError:
            outcome, kind = "cancelled", "cancelled"
            raise
        finally:
            text = "".join(metrics["text"])
            usage, estimated = costs.normalize_usage(request.messages, text, metrics["usage"])
            if not text and metrics["usage"] is None and kind in {"auth", "bad_request", "rate_limit"}:
                usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0,
                         "prompt_tokens_details": {"cached_tokens": 0}}
            cost = costs.estimate(usage, provider.name)
            if result is not None:
                result.usage = usage
                result.cost = cost
                result.cost_estimated = estimated
            first = metrics["first_token"]
            attempt = {
                **common, "model": metrics["model"], "status": outcome, "error_kind": kind,
                "first_token": round(first, 4) if first is not None else None,
                "duration": round(perf_counter() - metrics["started"], 4),
                "prompt_tokens": usage["prompt_tokens"], "completion_tokens": usage["completion_tokens"],
                "cached_tokens": usage["prompt_tokens_details"]["cached_tokens"],
                "cost": cost, "cost_estimated": estimated,
            }
            try:
                budget_state = budget.record(day, reserved, cost)
                if budget_state and budget_state["warning"]:
                    log.warning("budget.warning", extra={**fields(request), **budget_state})
            finally:
                log.log(logging.INFO if outcome == "done" else logging.WARNING,
                        "llm.attempt", extra=attempt)
                on_attempt({"usage": usage, "cost": cost, "cost_estimated": estimated})


async def generate(request: Request, on_delta: Callable[[str], None],
                   on_status: Callable[[dict], None], on_attempt: Callable[[dict], None]) -> Result:
    provider = make_provider(PROVIDER, request)
    key = cache.make_key(request, provider.name, provider.model)
    request.metadata["cache_key"] = key
    cached, action = cache.get(key, request.metadata["fresh"])
    log.info("cache.lookup", extra={
        **fields(request), "action": action, "provider": provider.name, "model": provider.model,
        "saved_cost": cached.cost if cached else 0.0,
    })
    if cached is not None:
        cached.cached = True
        cached.cost = 0.0
        cached.cost_estimated = False
        cached.usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0,
                        "prompt_tokens_details": {"cached_tokens": 0}}
        on_status({"status": "running", "cached": True, "provider": cached.provider,
                   "model": cached.model, "detail": "З кешу."})
        on_delta(cached.text)
        return cached
    try:
        result = await asyncio.wait_for(
            _generate(provider, request, on_delta, on_status, on_attempt), TOTAL_TIMEOUT)
    except asyncio.TimeoutError:
        raise ProviderError("total_timeout", "Вичерпано загальний час на чернетку.",
                            retryable=True) from None
    if not request.metadata.get("fallback") and result.finish_reason == "stop":
        cache.put(key, result)
    return result


async def _generate(provider: Provider, request: Request, on_delta: Callable[[str], None],
                    on_status: Callable[[dict], None], on_attempt: Callable[[dict], None]) -> Result:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + TOTAL_TIMEOUT
    for number in range(1, MAX_ATTEMPTS + 1):
        try:
            return await _run(provider, request, number, False, on_delta, on_status, on_attempt)
        except ProviderError as error:
            last_error = error
            if error.kind == "budget":
                raise
            if error.kind not in TEMPORARY or not error.retryable or number == MAX_ATTEMPTS:
                break
            delay = min(BACKOFF_MAX, BACKOFF_BASE * 2 ** (number - 1)
                        * random.uniform(0.5, 1.5))
            delay = max(delay, error.retry_after or 0)
            if loop.time() + delay >= deadline:
                on_status({"status": "queued", "reason": "retry_budget",
                           "detail": "Пауза перед повтором не вміщується в залишок часу."})
                break
            log.warning("llm.retry", extra={**fields(request), "attempt": number,
                                           "error_kind": error.kind, "delay": delay})
            on_status({"status": "queued", "retry_in": delay,
                       "detail": f"Повтор через {delay:.2f} с."})
            await asyncio.sleep(delay)
    if FALLBACK != "none":
        backup = make_provider(FALLBACK, request, fallback=True)
        request.metadata["fallback"] = True
        log.warning("llm.fallback", extra={**fields(request), "attempt": number + 1,
                                          "provider": backup.name, "model": backup.model})
        return await _run(backup, request, number + 1, True, on_delta, on_status, on_attempt)
    raise last_error
