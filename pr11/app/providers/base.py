from dataclasses import dataclass, field
from typing import AsyncGenerator, Protocol


@dataclass
class Request:
    messages: list[dict]
    max_tokens: int
    temperature: float
    model: str | None = None
    metadata: dict = field(default_factory=dict)


@dataclass
class Chunk:
    text: str
    usage: dict | None = None
    finish_reason: str | None = None
    model: str | None = None


@dataclass
class Result:
    text: str
    provider: str
    model: str
    usage: dict | None = None
    finish_reason: str | None = None
    elapsed: float | None = None
    cost: float = 0.0
    cost_estimated: bool = False
    cached: bool = False


class ProviderError(Exception):
    def __init__(self, kind: str, message: str, *, retryable: bool = False,
                 retry_after: float | None = None, resets_at: str | None = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.retryable = retryable
        self.retry_after = retry_after
        self.resets_at = resets_at


class Provider(Protocol):
    name: str
    model: str

    async def complete(self, request: Request) -> Result: ...

    def stream(self, request: Request) -> AsyncGenerator[Chunk, None]: ...
