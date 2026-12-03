"""Веб-рівень застосунку."""

import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from . import llm

app = FastAPI(title="Помічник служби підтримки — ПР3")

logger = logging.getLogger(__name__)

INDEX_PAGE = Path(__file__).parent / "templates" / "index.html"
CONTEXT_FILE = Path(__file__).parent.parent / "context.md"

class Question(BaseModel):
    question: str

def load_context() -> str:
    return CONTEXT_FILE.read_text(encoding="utf-8")

@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return INDEX_PAGE.read_text(encoding="utf-8")

@app.post("/api/ask")
def api_ask(payload: Question):
    if not payload.question.strip():
        raise HTTPException(
            status_code=400,
            detail="Введіть запитання."
        )

    try:
        return llm.ask(
            payload.question.strip(),
            load_context()
        )

    except llm.LLMError as exc:
        logger.warning(
            "LLM error: %s, status: %s",
            str(exc),
            exc.status_code
        )

        raise HTTPException(
            status_code=exc.status_code,
            detail=str(exc)
        ) from None

    except Exception as exc:
        logger.error(
        "Application error: %s",
        type(exc).__name__
    )

    raise HTTPException(
        status_code=500,
        detail="Внутрішня помилка застосунку."
    ) from None


