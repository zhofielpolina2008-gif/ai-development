import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median


def load(path: Path, since: str | None = None) -> list[dict]:
    records = []
    broken = 0
    with path.open(encoding="utf-8") as file:
        for line in file:
            if not line.strip():
                continue
            try:
                record = json.loads(line)
                if not isinstance(record, dict):
                    raise ValueError
            except ValueError:
                broken += 1
                continue
            if not since or record.get("ts", "") >= since:
                records.append(record)
    if broken:
        print(f"Пропущено некоректних рядків: {broken}", file=sys.stderr)
    return records


def select(records: list[dict], event: str) -> list[dict]:
    return [record for record in records if record.get("event") == event]


def group(records: list[dict], key: str) -> dict:
    groups = defaultdict(list)
    for record in records:
        groups[record.get(key)].append(record)
    return groups


def total(records: list[dict], field: str) -> float:
    return sum(record.get(field) or 0 for record in records)


def distribution(records: list[dict]) -> str:
    values = sorted(record["duration"] for record in records)
    if not values:
        return "немає викликів"
    p95 = values[max(0, math.ceil(len(values) * 0.95) - 1)]
    return f"n={len(values)}, медіана={median(values):.3f} с, p95={p95:.3f} с, max={max(values):.3f} с"


def summary(records: list[dict]) -> None:
    if not records:
        print("Записів немає")
        return
    print(f"Записів: {len(records)}; від {records[0]['ts']} до {records[-1]['ts']}")
    for event, count in Counter(record.get("event") for record in records).most_common():
        print(f"  {count:>5} {event}")
    print("Рівні:", dict(Counter(record.get("level") for record in records)))


def slow(records: list[dict]) -> None:
    attempts = select(records, "llm.attempt")
    print(distribution(attempts))
    for provider, rows in group(attempts, "provider").items():
        print(provider, distribution(rows))
    hours = defaultdict(list)
    for row in attempts:
        hours[row["ts"][:13]].append(row)
    for hour, rows in sorted(hours.items()):
        print(hour, distribution(rows))
    print("Найповільніші:")
    for row in sorted(attempts, key=lambda item: item["duration"], reverse=True)[:10]:
        first = row.get("first_token")
        generation = row["duration"] - first if first is not None else None
        first_text = f"{first:.3f}" if first is not None else "—"
        generation_text = f"{generation:.3f}" if generation is not None else "—"
        print(f"{row['draft_id']} {row['model']} спроба {row['attempt']}: "
              f"черга {row['queue']:.3f}, перший {first_text}, генерація {generation_text}, "
              f"разом {row['duration']:.3f} с")


def failed(records: list[dict]) -> None:
    attempts = select(records, "llm.attempt")
    drafts = select(records, "draft.finished")
    errors = [row for row in attempts if row["status"] != "done"]
    print("Невдалі спроби:", dict(Counter(row["error_kind"] for row in errors)))
    print("Кінцеві стани:", dict(Counter(row["status"] for row in drafts)))
    print("Кінцеві помилки:", dict(Counter(
        row["error_kind"] for row in drafts if row["status"] == "failed")))
    first_failed = {row["draft_id"] for row in errors if row["attempt"] == 1}
    recovered = sum(row["draft_id"] in first_failed and row["status"] == "done" for row in drafts)
    print(f"Успіх після невдалої першої спроби: {recovered}/{len(first_failed)}")
    print(f"Вартість невдалих спроб: {total(errors, 'cost'):.6f} $")


def repeated(records: list[dict]) -> None:
    attempts = select(records, "llm.attempt")
    print("Повторні виклики за ключем:")
    for key, count in Counter(row["key"] for row in attempts).most_common(10):
        if count > 1:
            print(f"{key} {count}")
    print("Чернетки з кількома спробами:")
    for draft_id, rows in group(attempts, "draft_id").items():
        if len(rows) > 1:
            print(draft_id, len(rows), f"{total(rows, 'cost'):.6f} $")
    minutes = Counter((row["client"], row["ts"][:16]) for row in select(records, "draft.created"))
    print("Серії замовлень за хвилину:")
    for (client, minute), count in minutes.most_common(10):
        if count > 1:
            print(client, minute, count)


def spend(records: list[dict]) -> None:
    attempts = select(records, "llm.attempt")
    drafts = select(records, "draft.finished")
    days = defaultdict(list)
    for row in attempts:
        days[row["ts"][:10]].append(row)
    for label, groups in (("День", days), ("Модель", group(attempts, "model")),
                          ("Клієнт", group(attempts, "client"))):
        print(label)
        for key, rows in groups.items():
            print(f"  {key}: {total(rows, 'cost'):.6f} $, "
                  f"вхід {total(rows, 'prompt_tokens')}, вихід {total(rows, 'completion_tokens')}")
    amount = total(attempts, "cost")
    average = amount / len(drafts) if drafts else 0
    failures = total([row for row in attempts if row["status"] != "done"], "cost")
    fallback = total([row for row in attempts if row.get("fallback")], "cost")
    print(f"Разом: {amount:.6f} $; середня чернетка: {average:.6f} $")
    print(f"Невдалі спроби: {failures:.6f} $; запасні: {fallback:.6f} $")
    print(f"Оцінки: {sum(bool(row.get('cost_estimated')) for row in attempts)}; "
          f"без вартості: {sum(row.get('cost') is None for row in attempts)}")


def cache_report(records: list[dict]) -> None:
    lookups = select(records, "cache.lookup")
    counts = Counter(row["action"] for row in lookups)
    eligible = counts["hit"] + counts["miss"]
    rate = counts["hit"] / eligible if eligible else 0
    print(f"Влучання: {counts['hit']}; промахи: {counts['miss']}; "
          f"обходи: {counts['bypass']}; вимкнено: {counts['disabled']}")
    print(f"Частка влучань: {rate:.1%}; заощаджено викликів: {counts['hit']}; "
          f"орієнтовно {total(lookups, 'saved_cost'):.6f} $")
    for key, count in Counter(row["key"] for row in lookups).most_common(10):
        if count > 1:
            print(key, count)


SECTIONS = {"summary": summary, "slow": slow, "failed": failed,
            "repeated": repeated, "spend": spend, "cache": cache_report}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("log", nargs="?", default="logs/app.jsonl")
    parser.add_argument("--since")
    parser.add_argument("--section", choices=["all", *SECTIONS], default="all")
    args = parser.parse_args()
    path = Path(args.log)
    if not path.is_file():
        print(f"Журналу немає: {path}", file=sys.stderr)
        return 1
    records = load(path, args.since)
    sections = SECTIONS if args.section == "all" else [args.section]
    for name in sections:
        print(f"\n=== {name}")
        SECTIONS[name](records)
    return 0


if __name__ == "__main__":
    sys.exit(main())
