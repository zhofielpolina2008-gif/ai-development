"""Веб-сторінка, звернення та рішення оператора."""

from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from . import workflow

INDEX_PAGE = Path(__file__).parent / "templates" / "index.html"


@asynccontextmanager
async def lifespan(app):
    workflow.recover()
    yield


app = FastAPI(title="Звернення клієнтів — ПР9", lifespan=lifespan)


class RequestIn(BaseModel):
    customer_id: str
    text: str
    mode: Literal["workflow", "agent"] = "workflow"


class DecisionIn(BaseModel):
    approve: bool
    comment: str = ""


def run_to_dict(run) -> dict:
    data = asdict(run)
    if "active" in data["elapsed"]:
        data["elapsed"]["total"] = data["elapsed"]["active"]
    return {"mode": "workflow", "limits": workflow.limits(), **data}


def answer_to_dict(result) -> dict:
    answer = asdict(result)
    answer["answer"] = answer.pop("text")
    return {"mode": "agent", **answer}


@app.get("/", response_class=HTMLResponse)
def page() -> str:
    return INDEX_PAGE.read_text(encoding="utf-8")


@app.get("/api/customers")
def api_customers() -> list[dict]:
    return workflow.customer_options()


@app.post("/api/reset")
def api_reset() -> dict:
    workflow.reset_shop()
    return {"ok": True}


@app.post("/api/requests")
def api_create(payload: RequestIn) -> dict:
    text = payload.text.strip()
    if not text:
        raise HTTPException(400, "Введіть текст звернення.")
    known = {row["customer_id"] for row in workflow.customer_options()}
    if payload.customer_id not in known:
        raise HTTPException(400, "Оберіть відомого клієнта.")
    if payload.mode == "agent":
        return answer_to_dict(workflow.ask_agent(text, payload.customer_id))
    return run_to_dict(workflow.start(text, payload.customer_id))


@app.get("/api/runs")
def api_runs(status: str | None = None) -> list[dict]:
    return [run_to_dict(run) for run in workflow.list_runs(status)]


@app.get("/api/runs/{run_id}")
def api_run(run_id: str) -> dict:
    run = workflow.read_run(run_id)
    if run is None:
        raise HTTPException(404, "Звернення не знайдено.")
    return run_to_dict(run)


@app.post("/api/runs/{run_id}/decision")
def api_decision(run_id: str, payload: DecisionIn) -> dict:
    try:
        return run_to_dict(workflow.resume(run_id, payload.approve, payload.comment))
    except KeyError as exc:
        raise HTTPException(404, "Звернення не знайдено.") from exc
