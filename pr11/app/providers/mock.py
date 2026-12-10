import asyncio
import os
import random
import re
from time import monotonic
from typing import AsyncGenerator

from dotenv import load_dotenv

from .. import samples
from .base import Chunk, ProviderError, Request, Result

load_dotenv()

FIRST_DELAY_MS = int(os.getenv("MOCK_FIRST_DELAY_MS", "600"))
DELAY_MS = int(os.getenv("MOCK_DELAY_MS", "40"))
FAILURE_RATE = float(os.getenv("MOCK_FAILURE_RATE", "0"))
FAILURE_KIND = os.getenv("MOCK_FAILURE_KIND", "unavailable")


class MockProvider:
    name = "mock"
    model = "mock-1"

    def __init__(self, timeout: float, simulate_failures: bool = True) -> None:
        self.timeout = timeout
        self.simulate_failures = simulate_failures

    async def complete(self, request: Request) -> Result:
        started = monotonic()
        chunks = [chunk async for chunk in self.stream(request)]
        return Result(
            "".join(chunk.text for chunk in chunks), self.name, self.model,
            usage=chunks[-1].usage, finish_reason=chunks[-1].finish_reason,
            elapsed=monotonic() - started,
        )

    async def stream(self, request: Request) -> AsyncGenerator[Chunk, None]:
        sample = samples.get(request.metadata.get("request_id"))
        if sample is None:
            raise ProviderError("bad_request", "Немає прикладу для цього звернення.")

        fault = None
        if self.simulate_failures and random.random() < FAILURE_RATE:
            fault = FAILURE_KIND

        await asyncio.sleep(FIRST_DELAY_MS / 1000)
        if fault == "timeout":
            await asyncio.sleep(self.timeout + 1)
        if fault == "rate_limit":
            raise ProviderError("rate_limit", "Провайдер просить зачекати.",
                                retryable=True, retry_after=1.5)
        if fault == "auth":
            raise ProviderError("auth", "Перевірте налаштування доступу до провайдера.")
        if fault == "bad_request":
            raise ProviderError("bad_request", "Провайдер не прийняв запит.")
        if fault == "unavailable":
            raise ProviderError("unavailable", "Провайдер тимчасово недоступний.",
                                retryable=True)

        for index, text in enumerate(re.findall(r"\S+\s*", sample["reply_example"])):
            if index:
                await asyncio.sleep(DELAY_MS / 1000)
            if fault == "mid_stream" and index == 4:
                raise ProviderError("unavailable", "Потік перервано під час генерації.",
                                    retryable=True)
            yield Chunk(text)
        incoming = sum(len(message["content"].split()) * 2 + 4 for message in request.messages)
        outgoing = len(sample["reply_example"].split()) * 2
        yield Chunk("", usage={"prompt_tokens": incoming, "completion_tokens": outgoing,
                              "total_tokens": incoming + outgoing},
                    finish_reason="stop")
