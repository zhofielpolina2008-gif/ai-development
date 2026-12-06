"""Два прогони ПР6. Запуск із pr6: python -m eval.run."""

import json
from pathlib import Path
from urllib.parse import urlsplit

from app import documents, index, keyword, llm, rag, retrieval

HERE = Path(__file__).parent


def load_questions():
    path = HERE / "questions.json"
    if not path.is_file():
        raise SystemExit("Підготуйте eval/questions.json на основі questions.example.json.")
    questions = json.loads(path.read_text(encoding="utf-8-sig"))["питання"]
    available = {name for name, _, _ in documents.load_documents()}
    if not 12 <= len(questions) <= 15:
        raise ValueError("У наборі має бути 12–15 питань.")
    for case in questions:
        if set(case["очікувані_документи"]) - available:
            raise ValueError("У наборі вказано невідомий файл з очікуваною відповіддю.")
    return questions


def measure(case, store, words, limit):
    answer = rag.answer(
        case["питання"], store, words, case.get("фільтри", {}), context_limit=limit
    )
    shown = [
        {"ref": ref, "source": hit.chunk.source, "score": hit.score,
         "metadata": hit.chunk.metadata}
        for ref, hit in enumerate(answer.retrieved, 1)
    ]
    positions = {
        name: [item["ref"] for item in shown if item["source"] == name]
        for name in case["очікувані_документи"]
    }
    return {
        **case, "expected_positions": positions, "context": answer.context,
        "shown": shown, "answer": answer.text, "found": answer.found,
        "cited": [source.ref for source in answer.sources], "reason": answer.reason,
        "model": answer.model, "elapsed": answer.elapsed, "usage": answer.usage,
        "error_status": answer.error_status, "provider_status": answer.provider_status,
    }


def main():
    endpoint = urlsplit(llm.BASE_URL or "")
    if endpoint.scheme != "https" or endpoint.hostname != "generativelanguage.googleapis.com":
        raise SystemExit("Для цього прогону потрібен налаштований HTTPS API Google Gemini.")

    cases = load_questions()
    store = index.load()
    words = keyword.build(store.chunks)
    baseline = retrieval.CONTEXT_CHUNKS
    alternative = 3 if baseline != 3 else 4
    data = {"model": llm.MODEL, "context_budget": retrieval.CONTEXT_BUDGET,
            "temperature": llm.TEMPERATURE, "runs": {}}
    output = HERE / "results.local.json"
    temporary = HERE / "results.tmp.local.json"

    for limit in (baseline, alternative):
        rows = data["runs"][str(limit)] = []
        for i, case in enumerate(cases, 1):
            record = measure(case, store, words, limit)
            rows.append(record)
            temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            temporary.replace(output)
            label = record["reason"] or "відповідь з джерелами"
            print(f"{limit} фрагменти · {i}/{len(cases)} · {case['вид']} · {label}", flush=True)


if __name__ == "__main__":
    main()
