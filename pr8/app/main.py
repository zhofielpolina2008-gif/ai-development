"""Веб-сторінка й обробка запитів помічника ПР8."""

from dataclasses import asdict
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from . import assistant, tools

app = FastAPI(title="Помічник клієнта — ПР8")
INDEX_PAGE = Path(__file__).parent / "templates" / "index.html"


class AskRequest(BaseModel):
    # Вибір клієнта на навчальній сторінці імітує вхід у кабінет.
    customer_id: str
    question: str


def answer_to_dict(result: assistant.Answer) -> dict:
    data = asdict(result)
    data["answer"] = data.pop("text")
    return data


@app.get("/", response_class=HTMLResponse)
def page() -> str:
    return INDEX_PAGE.read_text(encoding="utf-8")


@app.get("/api/customers")
def api_customers() -> list[dict]:
    return tools.customers()


@app.get("/api/tools")
def api_tools() -> list[dict]:
    return tools.specs()


@app.post("/api/reset")
def api_reset() -> dict:
    tools.reset()
    return {"ok": True}


@app.post("/api/ask")
def api_ask(payload: AskRequest) -> dict:
    question = payload.question.strip()
    if not question:
        raise HTTPException(400, "Введіть питання.")
    known = {customer["customer_id"] for customer in tools.customers()}
    if payload.customer_id not in known:
        raise HTTPException(400, "Оберіть відомого клієнта на сторінці.")
    return answer_to_dict(assistant.answer(question, payload.customer_id))
