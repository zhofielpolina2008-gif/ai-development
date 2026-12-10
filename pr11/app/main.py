import json
import logging
from pathlib import Path
from time import perf_counter
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException

from . import budget, cache, costs, drafting, gateway, jobs, limits, samples, telemetry

telemetry.setup()
log = logging.getLogger("app.http")
app = FastAPI(title="Помічник оператора — ПР11")
INDEX_PAGE = Path(__file__).parent / "templates" / "index.html"


class DraftIn(BaseModel):
    request_id: str = Field(min_length=1, max_length=80)
    client: str = Field(default="anonymous", min_length=1, max_length=80)
    fresh: bool = False


@app.middleware("http")
async def request_context(request: Request, call_next):
    request_id = telemetry.new_request_id()
    token = telemetry.request_id_var.set(request_id)
    started = perf_counter()
    try:
        try:
            response = await call_next(request)
        except Exception as error:
            log.error("http.unhandled", extra=telemetry.exception_fields(error))
            response = error_response(500, "unknown", "Сталася помилка застосунку.",
                                      retryable=True)
        response.headers["X-Request-ID"] = request_id
        route = request.scope.get("route")
        log.info("http.request", extra={
            "method": request.method, "path": getattr(route, "path", "unmatched"),
            "status": response.status_code, "duration_ms": round((perf_counter() - started) * 1000, 2),
        })
        return response
    finally:
        telemetry.request_id_var.reset(token)


def error_response(status: int, kind: str, message: str,
                   retryable: bool = False, headers: dict | None = None) -> JSONResponse:
    return JSONResponse({"error": {
        "kind": kind, "message": message, "request_id": telemetry.request_id_var.get(),
        "retryable": retryable,
    }}, status_code=status, headers=headers)


def missing_draft() -> JSONResponse:
    return error_response(404, "not_found", "Чернетку не знайдено.")


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, error: RequestValidationError) -> JSONResponse:
    return error_response(422, "bad_request", "Перевірте поля запиту.")


@app.exception_handler(HTTPException)
async def http_error(request: Request, error: HTTPException) -> JSONResponse:
    if error.status_code == 404:
        return error_response(404, "not_found", "Адресу не знайдено.")
    return error_response(error.status_code, "http_error", "Запит не вдалося виконати.",
                          headers=error.headers)


@app.get("/", response_class=HTMLResponse)
def page() -> str:
    return INDEX_PAGE.read_text(encoding="utf-8")


@app.get("/api/health")
async def api_health() -> dict:
    return {"gateway": gateway.settings(), "limits": limits.settings(),
            "cache": cache.settings(), "budget": budget.settings(),
            "prompt_version": drafting.PROMPT_VERSION, "log_file": telemetry.settings()["log_file"]}


@app.get("/api/usage")
async def api_usage() -> dict:
    return {"budget": budget.status(), "cache": cache.stats(), "pricing": costs.settings()}


@app.get("/api/requests")
def api_requests() -> list[dict]:
    return [samples.public(sample) for sample in samples.all_samples()]


@app.post("/api/drafts", status_code=202)
async def api_create(payload: DraftIn):
    sample = samples.get(payload.request_id)
    if sample is None:
        return error_response(404, "not_found", "Звернення не знайдено.")
    try:
        limits.acquire(payload.client)
    except limits.RateLimited as error:
        return error_response(429, "rate_limit", "Забагато замовлень від цього клієнта.",
                              retryable=True,
                              headers={"Retry-After": str(error.retry_after)})
    return jobs.start(sample, payload.client, telemetry.request_id_var.get(), payload.fresh).snapshot()


@app.get("/api/drafts")
async def api_drafts() -> list[dict]:
    return [draft.snapshot() for draft in jobs.list_drafts()]


@app.get("/api/drafts/{draft_id}")
async def api_draft(draft_id: str):
    draft = jobs.get(draft_id)
    return draft.snapshot() if draft else missing_draft()


@app.get("/api/drafts/{draft_id}/events")
async def api_events(draft_id: str, request: Request):
    draft = jobs.get(draft_id)
    if draft is None:
        return missing_draft()
    try:
        since = max(0, int(request.headers.get("last-event-id", "0")))
    except ValueError:
        since = 0

    async def stream() -> AsyncIterator[str]:
        async for event in jobs.subscribe(draft, since):
            if event is None:
                yield ": ping\n\n"
                continue
            data = json.dumps(event["data"], ensure_ascii=False)
            yield f"id: {event['id']}\nevent: {event['event']}\ndata: {data}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/drafts/{draft_id}/cancel")
async def api_cancel(draft_id: str):
    draft = jobs.get(draft_id)
    if draft is None:
        return missing_draft()
    if draft.status in jobs.TERMINAL or draft.cancel_requested:
        return error_response(409, "conflict", "Чернетку вже завершено або скасовано.")
    await jobs.cancel(draft)
    return draft.snapshot()
