"""Зберегти журнал і відповіді для одного з трьох прогонів ПР8."""

import argparse
import json
import os
from dataclasses import asdict
from pathlib import Path

from app import assistant, tools

HERE = Path(__file__).resolve().parent


def run(mode: str) -> None:
    path = HERE / "questions.json"
    cases = json.loads(path.read_text(encoding="utf-8-sig"))
    supplied = json.loads((HERE / "questions.example.json").read_text(encoding="utf-8-sig"))
    ids = {case["id"] for case in cases}
    if not {case["id"] for case in supplied} <= ids or len(ids) < len(supplied) + 5:
        raise SystemExit("Потрібні всі питання викладача й п’ять власних.")
    if len(cases) != len(ids):
        raise SystemExit("Ідентифікатори питань мають бути різними.")

    rounds = 2 if mode == "limit" else 3
    failure_rate = "0.3" if mode == "failure" else "0"
    os.environ["SHOP_FAILURE_RATE"] = failure_rate
    tools.reset()
    output = HERE / f"{mode}.local.json"
    report = {"max_rounds": rounds, "shop_failure_rate": float(failure_rate), "questions": []}

    for case in cases:
        answer = assistant.answer(case["question"], case["customer"], max_rounds=rounds)
        report["questions"].append({"case": case, "result": asdict(answer)})
        temporary = output.with_suffix(".pending.local.json")
        temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(output)
        print(f"{case['id']} · {answer.rounds} звернень · {answer.stopped}", flush=True)

    print(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Прогін питань ПР8.")
    parser.add_argument("mode", choices=("baseline", "limit", "failure"))
    run(parser.parse_args().mode)
