"""Цикл модель → інструменти → модель й журнал для сторінки."""

import json
import os
from dataclasses import dataclass, field
from time import perf_counter

from . import llm, tools

MAX_ROUNDS = max(1, int(os.getenv("TOOL_MAX_ROUNDS", "3")))


@dataclass
class ToolTrace:
    round: int
    name: str
    arguments: str
    status: str
    reason: str | None = None
    result: dict | None = None
    elapsed: float | None = None


@dataclass
class Answer:
    text: str = ""
    calls: list[ToolTrace] = field(default_factory=list)
    rounds: int = 0
    stopped: str = "answer"
    model: str | None = None
    elapsed: dict = field(default_factory=lambda: {"model": 0.0, "tools": 0.0})
    usage: dict | None = None


def finish(result, stopped, message):
    result.stopped = stopped
    last_return = next(
        (call.result for call in reversed(result.calls) if call.name == "create_return" and call.status == "ok"),
        None,
    )
    if last_return:
        result.text = (
            f"Заявка на повернення {last_return['return_id']} вже є в системі. "
            f"{last_return['next_steps']} {message}"
        )
    else:
        latest_error = next((call.reason for call in reversed(result.calls) if call.reason), None)
        result.text = f"{message} {latest_error}" if latest_error else message
    return result


def answer(question: str, customer_id: str, *, max_rounds: int = MAX_ROUNDS) -> Answer:
    messages = llm.build_messages(question)
    advertised = tools.specs()
    context = tools.Context(customer_id, question)
    result = Answer(model=llm.MODEL)

    for round_no in range(1, max_rounds + 1):
        result.rounds = round_no
        started = perf_counter()
        final_round = round_no == max_rounds
        try:
            response = llm.chat(messages, advertised, "auto")
        except llm.LLMError as error:
            result.elapsed["model"] += perf_counter() - started
            return finish(result, "model_error", str(error))
        result.elapsed["model"] += perf_counter() - started
        result.model = response["model"]
        if response["usage"]:
            if result.usage is None:
                result.usage = dict.fromkeys(("prompt_tokens", "completion_tokens", "total_tokens"), 0)
            for key in result.usage:
                result.usage[key] += response["usage"].get(key) or 0

        message = response["message"]
        pending = message.get("tool_calls") or []
        if not pending:
            text = (message.get("content") or "").strip()
            if text:
                result.text = text
                return result
            return finish(result, "empty_answer", "Модель не надала текстової відповіді.")

        if any(not isinstance(call, dict) or not call.get("id") for call in pending):
            return finish(result, "invalid_tool_call", "Модель повернула виклик без ідентифікатора.")
        if len({call["id"] for call in pending}) != len(pending):
            return finish(result, "invalid_tool_call", "Модель повторила ідентифікатор виклику.")
        messages.append(message)
        write_seen = any(call.name == "create_return" and call.status == "ok" for call in result.calls)
        for pending_call in pending:
            function = pending_call.get("function") or {}
            name = function.get("name") or ""
            arguments = function.get("arguments") or ""
            started = perf_counter()
            if final_round:
                outcome = tools.failure("rejected", "limit", "Вичерпано ліміт звертань до моделі.")
            elif name == "create_return" and write_seen:
                outcome = tools.failure("rejected", "return_limit", "Одне питання може створити одну заявку.")
            else:
                outcome = tools.call(name, arguments, context)
                write_seen = write_seen or (name == "create_return" and outcome.status == "ok")
            duration = perf_counter() - started
            result.elapsed["tools"] += duration
            result.calls.append(ToolTrace(
                round_no, name, arguments, outcome.status, outcome.reason, outcome.content, duration,
            ))
            messages.append({
                "role": "tool", "tool_call_id": pending_call["id"],
                "content": json.dumps(outcome.content, ensure_ascii=False),
            })
        if final_round:
            return finish(result, "limit", "Досягнуто ліміту звертань. Повну відповідь не сформовано.")

    return finish(result, "limit", "Досягнуто ліміту звертань.")
