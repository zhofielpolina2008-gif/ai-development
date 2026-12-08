
import asyncio
import os
import random
from collections.abc import Callable
from contextlib import aclosing
from time import monotonic

from dotenv import load_dotenv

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

        # Запасний mock віддає приклад без навмисно ввімкнених збоїв.
        return MockProvider(TIMEOUT, simulate_failures=not fallback)

    from .providers.openai_compat import OpenAICompatProvider

    model = (request.model or MODEL) if name == "openai" else name
    return OpenAICompatProvider(
        os.getenv("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/"),
        os.getenv("LLM_API_KEY", ""), model or "", TIMEOUT,
    )


async def _attempt(provider: Provider, request: Request,
                   on_delta: Callable[[str], None]) -> Result:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + TIMEOUT
    started = monotonic()
    text = []
    usage = None
    finish_reason = None
    model = provider.model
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
                model = chunk.model
            if chunk.usage is not None:
                usage = chunk.usage
            if chunk.finish_reason:
                finish_reason = chunk.finish_reason
            if chunk.text:
                idle_deadline = loop.time() + IDLE_TIMEOUT
                text.append(chunk.text)
                on_delta(chunk.text)
    full_text = "".join(text)
    if not full_text.strip():
        raise ProviderError("unavailable", "Провайдер повернув порожню чернетку.",
                            retryable=True)
    return Result(full_text, provider.name, model, usage, finish_reason,
                  monotonic() - started)


async def generate(request: Request, on_delta: Callable[[str], None],
                   on_status: Callable[[dict], None]) -> Result:
    """Очікування місця, спроби, паузи та запасний варіант мають спільний бюджет."""
    try:
        return await asyncio.wait_for(_generate(request, on_delta, on_status), TOTAL_TIMEOUT)
    except asyncio.TimeoutError:
        raise ProviderError("total_timeout", "Вичерпано загальний час на чернетку.",
                            retryable=True) from None


async def _generate(request: Request, on_delta: Callable[[str], None],
                    on_status: Callable[[dict], None]) -> Result:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + TOTAL_TIMEOUT
    provider = make_provider(PROVIDER, request)
    for number in range(1, MAX_ATTEMPTS + 1):
        try:
            return await _run(provider, request, number, False, on_delta, on_status)
        except ProviderError as error:
            last_error = error
            if error.kind not in TEMPORARY or not error.retryable or number == MAX_ATTEMPTS:
                break
            delay = min(BACKOFF_MAX, BACKOFF_BASE * 2 ** (number - 1)
                        * random.uniform(0.5, 1.5))
            delay = max(delay, error.retry_after or 0)
            if loop.time() + delay >= deadline:
                on_status({"status": "queued", "reason": "retry_budget",
                           "detail": "Пауза перед повтором не вміщується в залишок часу."})
                break
            on_status({"status": "queued", "retry_in": delay,
                       "detail": f"Повтор через {delay:.2f} с."})
            await asyncio.sleep(delay)
    if FALLBACK != "none":
        backup = make_provider(FALLBACK, request, fallback=True)
        return await _run(backup, request, number + 1, True, on_delta, on_status)
    raise last_error


async def _run(provider: Provider, request: Request, number: int, fallback: bool,
               on_delta: Callable[[str], None], on_status: Callable[[dict], None]) -> Result:
    if _slots.locked():
        on_status({"status": "queued", "detail": "Очікування вільного місця."})
    async with _slots:
        on_status({
            "status": "running", "attempt": number, "provider": provider.name,
            "model": provider.model, "fallback": fallback, "reset_text": True,
        })
        try:
            return await _attempt(provider, request, on_delta)
        except ProviderError as error:
            on_status({"status": "running", "failure": error.kind,
                       "retry_after": error.retry_after, "detail": error.message})
            raise
