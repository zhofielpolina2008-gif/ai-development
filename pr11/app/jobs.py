import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime
from time import perf_counter
from typing import AsyncIterator
from uuid import uuid4

from . import drafting, gateway, telemetry
from .providers.base import ProviderError

TERMINAL = {"done", "failed", "cancelled"}
KEEP_FINISHED = 50
log = logging.getLogger("app.jobs")


@dataclass
class Draft:
    draft_id: str
    request_id: str
    client: str
    trace_id: str
    fresh: bool = False
    cached: bool = False
    cost: float = 0.0
    cost_estimated: bool = False
    cancel_requested: bool = False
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
            "trace_id": self.trace_id, "fresh": self.fresh, "cached": self.cached,
            "cost": self.cost, "cost_estimated": self.cost_estimated,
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
        except asyncio.TimeoutError:
            yield None


def _fields(draft: Draft) -> dict:
    return {"draft_id": draft.draft_id, "request_id": draft.trace_id,
            "client": telemetry.client_id(draft.client),
            "prompt_version": drafting.PROMPT_VERSION}


def start(sample: dict, client: str, trace_id: str, fresh: bool = False) -> Draft:
    draft = Draft(uuid4().hex, sample["id"], client, trace_id, fresh=fresh,
                  created_at=datetime.now().isoformat(timespec="seconds"))
    _drafts[draft.draft_id] = draft
    log.info("draft.created", extra={**_fields(draft), "fresh": fresh})
    emit(draft, "status", {"status": "queued"})
    draft.task = asyncio.create_task(_work(draft, sample))
    return draft


async def cancel(draft: Draft) -> None:
    draft.cancel_requested = True
    if draft.task is not None:
        task = draft.task
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    if draft.status not in TERMINAL:
        _finish(draft, "cancelled", "cancelled", {"text": draft.text})


def _finish(draft: Draft, status: str, event: str, data: dict) -> None:
    draft.elapsed["total"] = round(perf_counter() - draft.started, 3)
    draft.status = status
    emit(draft, event, {**data, "elapsed": dict(draft.elapsed), "cost": draft.cost,
                        "cost_estimated": draft.cost_estimated, "usage": draft.usage,
                        "cached": draft.cached, "attempts": draft.attempts})
    log.log(logging.ERROR if status == "failed" else logging.INFO, "draft.finished", extra={
        **_fields(draft), "status": status, "attempts": draft.attempts,
        "provider": draft.provider, "model": draft.model, "fallback": draft.fallback,
        "cached": draft.cached, "fresh": draft.fresh, "elapsed": dict(draft.elapsed),
        "cost": draft.cost, "cost_estimated": draft.cost_estimated,
        "error_kind": draft.error["kind"] if draft.error else None,
        "prompt_tokens": (draft.usage or {}).get("prompt_tokens", 0),
        "completion_tokens": (draft.usage or {}).get("completion_tokens", 0),
    })
    finished = [key for key, item in _drafts.items() if item.status in TERMINAL]
    for key in finished[:-KEEP_FINISHED]:
        del _drafts[key]


async def _work(draft: Draft, sample: dict) -> None:
    def status(data: dict) -> None:
        if draft.status in TERMINAL:
            return
        draft.status = data["status"]
        if data.get("cached"):
            draft.cached = True
            draft.provider = data["provider"]
            draft.model = data["model"]
        if "attempt" in data:
            draft.attempts = data["attempt"]
            draft.provider = data["provider"]
            draft.model = data["model"]
            draft.fallback = data["fallback"]
            draft.text = ""
        emit(draft, "status", {**data, "attempt": draft.attempts, "provider": draft.provider,
                               "model": draft.model, "fallback": draft.fallback, "cached": draft.cached})

    def delta(text: str) -> None:
        if draft.status in TERMINAL:
            return
        event = {"text": text}
        if "first_token" not in draft.elapsed:
            draft.elapsed["first_token"] = round(perf_counter() - draft.started, 3)
            event["elapsed"] = dict(draft.elapsed)
        draft.text += text
        emit(draft, "delta", event)

    def attempt(data: dict) -> None:
        draft.cost = round(draft.cost + data["cost"], 12)
        draft.cost_estimated = draft.cost_estimated or data["cost_estimated"]
        if draft.usage is None:
            draft.usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        for key in draft.usage:
            draft.usage[key] += data["usage"][key]

    try:
        request = drafting.build_request(sample)
        request.metadata.update(trace_id=draft.trace_id, draft_id=draft.draft_id,
                                client=telemetry.client_id(draft.client), fresh=draft.fresh)
        result = await gateway.generate(request, delta, status, attempt)
        if draft.cancel_requested:
            raise asyncio.CancelledError
        if draft.status in TERMINAL:
            return
        draft.text = result.text
        draft.provider = result.provider
        draft.model = result.model
        if result.cached:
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
        if draft.cancel_requested:
            _finish(draft, "cancelled", "cancelled", {"text": draft.text})
            return
        if isinstance(error, ProviderError):
            failure = error
        else:
            log.error("draft.unhandled", extra={**_fields(draft), **telemetry.exception_fields(error)})
            failure = ProviderError("unknown", "Сталася помилка під час генерації.",
                                    retryable=True)
        draft.error = {
            "kind": failure.kind, "message": failure.message,
            "retryable": failure.retryable, "request_id": draft.trace_id,
        }
        if failure.resets_at:
            draft.error["resets_at"] = failure.resets_at
        _finish(draft, "failed", "error", {**draft.error, "text": draft.text})
    finally:
        draft.task = None
