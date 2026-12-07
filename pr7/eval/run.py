"""Оцінювання одного прогону ПР7. Запуск із папки pr7: python -m eval.run --max-side 1600."""

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path

from app import extraction, rules

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"
CRITICAL = {"supplier.iban", "supplier.code", "total"}
NUMERIC = {"quantity", "price", "amount", "total_without_vat", "vat", "total"}
TOTALS = {"total_without_vat", "vat", "total"}


def flatten(value, prefix=""):
    if isinstance(value, dict):
        for key, child in value.items():
            yield from flatten(child, f"{prefix}.{key}" if prefix else key)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from flatten(child, f"{prefix}.{index}")
    else:
        yield prefix, value


def normalized(field, value):
    if value is None:
        return None
    if field == "document_type":
        return "рахунок" if value == "рахунок" else "інший"
    if field == "supplier.iban":
        return rules.iban_digits(str(value))
    if field in {"supplier.code", "buyer.code"}:
        return rules.compact(str(value))
    if field.rsplit(".", 1)[-1] in NUMERIC:
        try:
            return rules.number_value(value)
        except ValueError:
            return str(value)
    return " ".join(str(value).translate(str.maketrans({"’": "'", "ʼ": "'", "‘": "'"})).split())


def field_status(wanted, actual):
    if wanted == actual:
        return "correct"
    if wanted is None:
        return "invented"
    return "missing" if actual is None else "wrong"


def related(field, issue):
    if field == issue.field or field.startswith(issue.field + "."):
        return True
    if issue.rule == "arithmetic_line":
        return field.rsplit(".", 1)[0] == issue.field.rsplit(".", 1)[0] and field.rsplit(".", 1)[-1] in NUMERIC
    if issue.rule == "arithmetic_subtotal":
        return field.startswith("items.") and field.endswith(".amount")
    if issue.rule == "arithmetic_vat":
        return field in {"vat", "total_without_vat", "supplier.code"}
    if issue.rule == "arithmetic_total":
        return field in TOTALS
    return False


def compare(expected, result):
    expected_doc = dict(expected["fields"])
    kind = expected_doc["document_type"]
    if kind is not None and kind != "рахунок":
        expected_doc["document_type"] = "інший"
    prior = {(issue.field, issue.rule) for issue in rules.check(expected_doc)}
    new_issues = [issue for issue in result.issues if (issue.field, issue.rule) not in prior]
    wanted = dict(flatten(expected_doc))
    actual = dict(flatten(result.document))
    fields = {}
    for field in sorted(wanted.keys() | actual.keys()):
        if field == "items":
            continue
        category = field_status(normalized(field, wanted.get(field)), normalized(field, actual.get(field)))
        linked = sorted({issue.rule for issue in new_issues if related(field, issue)})
        fields[field] = {
            "expected": wanted.get(field),
            "actual": actual.get(field),
            "status": category,
            "related_checks": linked if category in {"wrong", "invented"} else [],
            "silent": category in {"wrong", "invented"} and result.decision == "auto",
        }
    return fields


def summarize(rows):
    by_variant = defaultdict(Counter)
    critical = Counter()
    decisions = Counter()
    for row in rows.values():
        counts = by_variant[row["variant"]]
        counts["files"] += 1
        if row.get("error"):
            counts["errors"] += 1
            continue
        result = row["result"]
        decisions[f'{row["expected_decision"]} -> {result["decision"]}'] += 1
        counts["decision_matches"] += row["expected_decision"] == result["decision"]
        counts["prompt_tokens"] += (result["usage"] or {}).get("prompt_tokens") or 0
        for field, info in row["fields"].items():
            counts[info["status"]] += 1
            counts["caught_by_related_checks"] += bool(info["related_checks"])
            counts["silent"] += info["silent"]
            if field in CRITICAL:
                critical[info["status"]] += 1
                critical["silent"] += info["silent"]
    return {"by_variant": by_variant, "critical_fields": critical, "decisions": decisions}


def run(max_side):
    expected = json.loads((SAMPLES / "expected.json").read_text(encoding="utf-8-sig"))
    own_path = SAMPLES / "own" / "expected.json"
    if not own_path.exists():
        raise SystemExit("Спочатку додайте два власні зразки та samples/own/expected.json.")
    own = json.loads(own_path.read_text(encoding="utf-8-sig"))
    if len(own) < 2 or any(Path(name).parent != Path("own") for name in own):
        raise SystemExit("Потрібні принаймні два ключі з іменами на кшталт own/my-sample.png.")
    expected.update(own)
    for name in expected:
        if not (SAMPLES / name).is_file():
            raise SystemExit(f"Немає зразка {name}.")

    report_path = ROOT / "eval" / f"results-{max_side}.local.json"
    report = {"max_side": max_side, "model": extraction.llm.MODEL, "files": {}}
    if report_path.exists():
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if report["model"] != extraction.llm.MODEL:
            raise SystemExit("Модель змінилася. Перейменуйте попередній файл результатів.")
    rows = report["files"]
    for name, reference in expected.items():
        if name in rows and not rows[name].get("error"):
            continue
        row = {
            "variant": "own" if name in own else reference["variant"],
            "expected_checks": reference["expected_checks"],
            "expected_decision": reference["expected_decision"],
        }
        try:
            result = extraction.process((SAMPLES / name).read_bytes(), max_side=max_side)
            row.update(result=asdict(result), fields=compare(reference, result))
        except (extraction.ImageError, extraction.LLMError) as exc:
            row.update(error=str(exc), status=exc.status_code, raw=getattr(exc, "raw", None))
        rows[name] = row
        report["summary"] = summarize(rows)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(name, row["error"] if row.get("error") else row["result"]["decision"], flush=True)
        if row.get("status") == 429:
            print("Ліміт запитів. Після його відновлення повторіть ту саму команду.")
            break
    print(report_path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Перевірити всі навчальні зразки ПР7.")
    parser.add_argument("--max-side", type=int, required=True, choices=range(1, 10001), metavar="PIXELS")
    run(parser.parse_args().max_side)
