"""Зберегти фактичні результати ПР9. Запуск із pr9: python -m eval.run comparison."""

import argparse
import json
import os
import random
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from app import store, tools, workflow

HERE = Path(__file__).resolve().parent


@contextmanager
def settings(**values):
    before = {key: os.environ.get(key) for key in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for key, value in before.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def shop_state():
    with settings(SHOP_FAILURE_RATE="0", SHOP_DELAY_MS="0"):
        return tools.snapshot()


def ordered(cases):
    for case in cases:
        if not case.get("after"):
            yield case
            yield from (row for row in cases if row.get("after") == case["id"])


def workflow_case(case, *, mode):
    result = workflow.start(case["text"], case["customer"])
    pending = asdict(result) if result.status == "awaiting_approval" else None
    if pending and mode != "limits":
        approve = bool(case["expect_action"]) and case["id"] != "r15"
        comment = "" if approve else "Дію не підтверджено оператором у контрольному прикладі."
        result = workflow.resume(result.run_id, approve, comment)
    return {
        "pending": pending,
        "run": asdict(result),
        "model_calls": result.data.get("model_calls", 0),
        "tokens": result.usage,
    }


def run(mode):
    p = HERE / "requests.json"
    cases = json.loads(p.read_text(encoding="utf-8-sig"))
    supplied = json.loads((HERE / "requests.example.json").read_text(encoding="utf-8-sig"))
    assert {row["id"] for row in supplied} <= {row["id"] for row in cases}
    assert len(cases) == len({row["id"] for row in cases}) and len(cases) >= len(supplied) + 3
    previous_dir = store.RUNS_DIR
    previous_budget = workflow.TOKEN_BUDGET
    limits = mode == "limits"
    file = HERE / f"{mode}.local.json"
    setups = (("workflow", 3), ("agent", 3)) if mode == "comparison" else (("workflow", 1),)
    content = []
    try:
        if limits:
            workflow.TOKEN_BUDGET = 100
        random.seed(9)
        with TemporaryDirectory() as temp, settings(SHOP_DELAY_MS="0",
                                                     SHOP_FAILURE_RATE="0.3" if mode == "failures" else "0"):
            for method, repetitions in setups:
                for repeat in range(1, repetitions + 1):
                    for case in ordered(cases[:1] if limits else cases):
                        if not case.get("after"):
                            tools.reset()
                            store.RUNS_DIR = Path(temp) / f"{method}-{repeat}-{case['id']}"
                        before = shop_state()
                        started = perf_counter()
                        if method == "workflow":
                            data = workflow_case(case, mode=mode)
                        else:
                            result = workflow.ask_agent(case["text"], case["customer"])
                            data = {"answer": asdict(result), "model_calls": result.rounds, "tokens": result.usage}
                        record = {"method": method, "repeat": repeat, "case": case,
                                  "elapsed": perf_counter() - started, **data,
                                  "before": before, "after": shop_state()}
                        content.append(record)
                        temporary = file.with_suffix(".pending.local.json")
                        temporary.write_text(json.dumps(content, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                        temporary.replace(file)
                        print(method, repeat, case["id"], data["model_calls"], flush=True)
    finally:
        store.RUNS_DIR = previous_dir
        workflow.TOKEN_BUDGET = previous_budget
    print(file)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Перевірка ПР9.")
    parser.add_argument("mode", choices=("comparison", "failures", "limits"))
    run(parser.parse_args().mode)
