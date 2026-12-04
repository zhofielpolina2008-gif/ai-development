from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from . import llm

app = FastAPI(title="Помічник служби підтримки — ПР4")

INDEX_PAGE = Path(__file__).parent / "templates" / "index.html"
CONTEXT_FILE = Path(__file__).parent.parent / "context.md"

class Turn(BaseModel):
      role: Literal["user", "assistant"]
      content: str

class ChatRequest(BaseModel):
      message: str
      history: list[Turn] = Field(default_factory=list)

def load_context() -> str:
    return CONTEXT_FILE.read_text(encoding="utf-8")

@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return INDEX_PAGE.read_text(encoding="utf-8")

@app.post("/api/chat")
def api_chat(payload: ChatRequest):
    message = payload.message.strip()

    if not message:
        raise HTTPException(
            status_code=400,
            detail="Введіть повідомлення."
        )

    history = [turn.model_dump() for turn in payload.history]

    try:
        return llm.ask(message, history, load_context())

    except llm.LLMError as error:
        raise HTTPException(
            status_code=error.status,
            detail=str(error)
        )

    except OSError:
        raise HTTPException(
            status_code=500,
            detail="Не вдалося прочитати правила магазину."
        )
