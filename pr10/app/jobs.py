

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime
from time import perf_counter
from typing import AsyncIterator
from uuid import uuid4

from . import drafting, gateway
from .providers.base import ProviderError

TERMINAL = {"done", "failed", "cancelled"}
KEEP_FINISHED = 50
log = logging.getLogger("uvicorn.error")


@dataclass
class Draft:
    draft_id: str
    request_id: str
    client: str
    trace_id: str
    status: str = "queued"
    text: str = ""
    attempts: int = 0
    provider: str | None = None
    model: str | None = None
    fallback: bool = False
    error: dict | None = None
    usage: dict | None = None
    elapsed: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""
    events: list[dict] = field(default_factory=list)
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = None
    started: float = field(default_factory=perf_counter)

    def snapshot(self) -> dict:
        return {
            "draft_id": self.draft_id, "request_id": self.request_id, "client": self.client,
            "status": self.status, "text": self.text, "attempts": self.attempts,
            "provider": self.provider, "model": self.model, "fallback": self.fallback,
            "error": self.error, "usage": self.usage, "elapsed": dict(self.elapsed),
            "warnings": self.warnings, "created_at": self.created_at, "updated_at": self.updated_at,
            "events": len(self.events),
        }


_drafts: dict[str, Draft] = {}


def get(draft_id: str) -> Draft | None:
    return _drafts.get(draft_id)


def list_drafts() -> list[Draft]:
    return list(reversed(_drafts.values()))[:KEEP_FINISHED]


def emit(draft: Draft, event: str, data: dict) -> None:
    draft.events.append({"id": len(draft.events) + 1, "event": event, "data": data})
    draft.updated_at = datetime.now().isoformat(timespec="seconds")
    draft.changed.set()
    draft.changed = asyncio.Event()
    if event != "delta":
        details = {key: value for key, value in data.items() if key != "text"}
        log.info("draft=%s request=%s event=%s %s", draft.draft_id, draft.trace_id, event, details)


async def subscribe(draft: Draft, since: int = 0) -> AsyncIterator[dict | None]:
    while True:
        pending = draft.events[since:]
        for event in pending:
            yield event
        since += len(pending)
        if since >= len(draft.events) and draft.status in TERMINAL:
            return
        if since < len(draft.events):
            continue
        try:
            await asyncio.wait_for(draft.changed.wait(), 10)
        except TimeoutError:
            yield None


def start(sample: dict, client: str, trace_id: str) -> Draft:
    draft = Draft(uuid4().hex, sample["id"], client, trace_id,
                  created_at=datetime.now().isoformat(timespec="seconds"))
    _drafts[draft.draft_id] = draft
    emit(draft, "status", {"status": "queued"})
    draft.task = asyncio.create_task(_work(draft, sample))
    return draft


def cancel(draft: Draft) -> None:
    # Викликається у веб-рівні лише для активної чернетки.
    _finish(draft, "cancelled", "cancelled", {"text": draft.text})
    if draft.task is not None:
        draft.task.cancel()


def _finish(draft: Draft, status: str, event: str, data: dict) -> None:
    draft.elapsed["total"] = round(perf_counter() - draft.started, 3)
    draft.status = status
    emit(draft, event, {**data, "elapsed": dict(draft.elapsed)})
    finished = [key for key, item in _drafts.items() if item.status in TERMINAL]
    for key in finished[:-KEEP_FINISHED]:
        del _drafts[key]


async def _work(draft: Draft, sample: dict) -> None:
    def status(data: dict) -> None:
        if draft.status in TERMINAL:
            return
        draft.status = data["status"]
        if "attempt" in data:
            draft.attempts = data["attempt"]
            draft.provider = data["provider"]
            draft.model = data["model"]
            draft.fallback = data["fallback"]
            draft.text = ""
        emit(draft, "status", {**data, "attempt": draft.attempts, "provider": draft.provider,
                               "model": draft.model, "fallback": draft.fallback})

    def delta(text: str) -> None:
        if draft.status in TERMINAL:
            return
        event = {"text": text}
        if "first_token" not in draft.elapsed:
            draft.elapsed["first_token"] = round(perf_counter() - draft.started, 3)
            event["elapsed"] = dict(draft.elapsed)
        draft.text += text
        emit(draft, "delta", event)

    try:
        result = await gateway.generate(drafting.build_request(sample), delta, status)
        if draft.status in TERMINAL:
            return
        draft.text = result.text
        draft.provider = result.provider
        draft.model = result.model
        draft.usage = result.usage
        draft.warnings = drafting.check(result.text, sample)
        if result.finish_reason == "length":
            draft.warnings.append("Досягнуто ліміту довжини. Перевірте, чи відповідь повна.")
        _finish(draft, "done", "done", {
            "text": draft.text, "provider": draft.provider, "model": draft.model,
            "usage": draft.usage, "attempts": draft.attempts, "fallback": draft.fallback,
            "warnings": draft.warnings,
        })
    except asyncio.CancelledError:
        if draft.status not in TERMINAL:
            _finish(draft, "cancelled", "cancelled", {"text": draft.text})
        raise
    except Exception as error:
        if draft.status in TERMINAL:
            return
        if isinstance(error, ProviderError):
            failure = error
        else:
            log.error("draft=%s unexpected=%s", draft.draft_id, type(error).__name__)
            failure = ProviderError("unknown", "Сталася помилка під час генерації.",
                                    retryable=True)
        draft.error = {
            "kind": failure.kind, "message": failure.message,
            "retryable": failure.retryable, "request_id": draft.trace_id,
        }
        _finish(draft, "failed", "error", {**draft.error, "text": draft.text})
    finally:
        draft.task = None
