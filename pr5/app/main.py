"""Сторінка та API на FastAPI."""

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from .search import DEFAULT_TOP_K, SIMILARITY_THRESHOLD, Search, client_filters

PAGE = Path(__file__).parent / "templates" / "index.html"
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app):
    app.state.search = None
    app.state.hint = "Індекс не збудовано. Виконайте python ingest.py."
    try:
        app.state.search = Search.load()
    except FileNotFoundError:
        pass
    except Exception:
        log.exception("Не вдалося завантажити пошук")
        app.state.hint = "Пошук не готовий. Запустіть python check_env.py та python ingest.py."
    yield


app = FastAPI(title="Пошук у базі знань — ПР5", lifespan=lifespan)


class SearchRequest(BaseModel):
    query: str
    mode: str = "both"
    top_k: int = Field(default=DEFAULT_TOP_K, ge=1, le=50)
    filters: dict[str, str] = Field(default_factory=dict)
    threshold: float | None = Field(default=None, ge=0, le=1)


@app.get("/", response_class=HTMLResponse)
def page():
    return PAGE.read_text(encoding="utf-8")


@app.get("/api/status")
def status():
    service = app.state.search
    state = service.status() if service else {"ready": False, "hint": app.state.hint}
    return {**state, "top_k": DEFAULT_TOP_K, "threshold": SIMILARITY_THRESHOLD}


@app.post("/api/search")
def search(payload: SearchRequest):
    query = payload.query.strip()
    if not query:
        raise HTTPException(400, "Введіть запит.")
    if payload.mode not in {"both", "semantic", "keyword"}:
        raise HTTPException(400, "Невідомий режим пошуку.")
    try:
        filters = client_filters(payload.filters)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc

    service = app.state.search
    if service is None:
        raise HTTPException(503, app.state.hint)
    threshold = SIMILARITY_THRESHOLD if payload.threshold is None else payload.threshold
    return service.run(query, payload.mode, payload.top_k, threshold, filters)
