import math
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from time import monotonic
from typing import AsyncGenerator

import openai

from .base import Chunk, ProviderError, Request, Result


def retry_seconds(value: str | None) -> float | None:
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            date = parsedate_to_datetime(value)
            if date.tzinfo is None:
                date = date.replace(tzinfo=timezone.utc)
            seconds = (date - datetime.now(timezone.utc)).total_seconds()
        except (ValueError, TypeError, OverflowError):
            return None
    return max(0, seconds) if math.isfinite(seconds) else None


def translate(error: openai.APIError) -> ProviderError:
    if isinstance(error, openai.APITimeoutError):
        return ProviderError("timeout", "Провайдер не відповів вчасно.", retryable=True)
    if isinstance(error, openai.APIConnectionError):
        return ProviderError("unavailable", "Звʼязок із провайдером перервано.", retryable=True)
    if isinstance(error, openai.APIStatusError):
        code = error.status_code
        retry_after = retry_seconds(error.response.headers.get("Retry-After"))
        if code == 429:
            return ProviderError("rate_limit", "Провайдер обмежив частоту запитів.",
                                 retryable=True, retry_after=retry_after)
        if code in (401, 403):
            return ProviderError("auth", "Перевірте налаштування доступу до провайдера.")
        if code == 408:
            return ProviderError("timeout", "Провайдер не відповів вчасно.",
                                 retryable=True, retry_after=retry_after)
        if code >= 500:
            return ProviderError("unavailable", "Провайдер тимчасово недоступний.",
                                 retryable=True, retry_after=retry_after)
        if 400 <= code < 500:
            return ProviderError("bad_request", "Провайдер не прийняв запит. Перевірте модель.")
    return ProviderError("unknown", "Не вдалося прочитати відповідь провайдера.")


class OpenAICompatProvider:
    name = "openai"

    def __init__(self, base_url: str, api_key: str, model: str, timeout: float) -> None:
        self.base_url = base_url
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    async def complete(self, request: Request) -> Result:
        started = monotonic()
        chunks = [chunk async for chunk in self.stream(request)]
        return Result(
            "".join(chunk.text for chunk in chunks), self.name,
            next((chunk.model for chunk in reversed(chunks) if chunk.model), self.model),
            next((chunk.usage for chunk in reversed(chunks) if chunk.usage), None),
            next((chunk.finish_reason for chunk in reversed(chunks) if chunk.finish_reason), None),
            monotonic() - started,
        )

    async def stream(self, request: Request) -> AsyncGenerator[Chunk, None]:
        if not self.api_key:
            raise ProviderError("auth", "Ключ доступу до провайдера не задано.")
        if not self.model or not self.base_url:
            raise ProviderError("bad_request", "Вкажіть адресу API і назву моделі.")
        finished = False
        try:
            async with openai.AsyncOpenAI(base_url=self.base_url, api_key=self.api_key,
                                          timeout=self.timeout, max_retries=0) as client:
                response = await client.chat.completions.create(
                    model=self.model, messages=request.messages, max_tokens=request.max_tokens,
                    temperature=request.temperature, stream=True,
                    stream_options={"include_usage": True},
                )
                async with response:
                    async for item in response:
                        choice = item.choices[0] if item.choices else None
                        usage = item.usage.model_dump() if item.usage is not None else None
                        finish_reason = choice.finish_reason if choice else None
                        if finish_reason:
                            finished = True
                        text = choice.delta.content if choice and choice.delta else None
                        yield Chunk(text or "", usage, finish_reason, item.model)
        except openai.APIError as error:
            raise translate(error) from None
        except openai.OpenAIError:
            raise ProviderError("bad_request", "Перевірте налаштування провайдера.") from None
        if not finished:
            raise ProviderError("unavailable", "Потік провайдера завершився завчасно.",
                                retryable=True)
