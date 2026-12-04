"""Запуск із pr5: python -m compare.run. Змінюємо тільки розмір фрагмента."""

import json
from pathlib import Path
from time import perf_counter

from app import documents, embeddings, index, keyword

HERE = Path(__file__).parent
TOP_K = max(3, index.DEFAULT_TOP_K)
METHODS = ("semantic", "keyword")


def measure(hits, expected, elapsed):
    rank = next((i for i, hit in enumerate(hits, 1) if hit.chunk.source == expected), None)
    ranked = [{"source": hit.chunk.source, "heading": hit.chunk.metadata.get("heading"),
               "score": hit.score} for hit in hits]
    return {"rank": rank, "top_score": hits[0].score if hits else None,
            "expected_score": hits[rank - 1].score if rank else None,
            "above_expected": ranked[:rank - 1] if rank else ranked,
            "results": ranked, "time_ms": round(elapsed * 1000, 3)}


def evaluate(cases, semantic, words, mode):
    rows = []
    for case in cases:
        filters = {}
        if mode == "filtered":
            if not case.get("filters"):
                continue
            filters = case["filters"]
        if mode == "client":
            if case.get("filters", {}).get("audience") == "персонал":
                continue
            filters = {**case.get("filters", {}), "audience": "клієнти", "status": "чинний"}

        query = case["query"]
        start = perf_counter()
        vector = embeddings.embed_query(query)
        hits = index.search(semantic, vector, TOP_K, filters, threshold=None)
        sem = measure(hits, case["expected"], perf_counter() - start)
        start = perf_counter()
        hits = keyword.search(words, query, TOP_K, filters)
        lex = measure(hits, case["expected"], perf_counter() - start)
        rows.append({**case, "filters": filters, "semantic": sem, "keyword": lex})
    return rows


def print_metrics(rows, label):
    for method in METHODS:
        ranks = [r[method]["rank"] for r in rows if r["expected"]]
        first = sum(rank == 1 for rank in ranks)
        third = sum(rank is not None and rank <= 3 for rank in ranks)
        print(f"{label}, {method}: hit@1 {first}/{len(ranks)}, hit@3 {third}/{len(ranks)}")


def calibrate(rows):
    outside = [r["semantic"]["top_score"] for r in rows if not r["expected"]]
    outside = [score for score in outside if score is not None]
    if not outside:
        return None
    found = [r["semantic"]["expected_score"] for r in rows if r["expected"]]
    scores = [0.0, 1.0, *(round(score, 4) + 0.0001 for score in outside)]

    def errors(threshold):
        lost = sum(score is not None and score < threshold for score in found)
        passed = sum(score >= threshold for score in outside)
        return lost + passed, lost, passed

    threshold = min((score for score in scores if score <= 1), key=lambda s: (*errors(s), s))
    _, lost, passed = errors(threshold)
    print(f"Поріг {threshold:.4f}: відсікає {lost} знайдених очікуваних документів; "
          f"пропускає {passed}/{len(outside)} запитів поза колекцією.")
    return {"threshold": round(threshold, 4), "lost": lost, "passed": passed,
            "outside_scores": outside, "found_before": sum(s is not None for s in found),
            "answerable": len(found)}


def load_queries(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return data
    return [
        {"query": case["запит"], "kind": case["вид"],
         "expected": case["очікуваний_документ"], "filters": case.get("фільтр", {})}
        for case in data["запити"]
    ]


def main():
    path = HERE / "queries.json"
    if not path.is_file():
        path = HERE / "queries.example.json"
    print(f"Набір запитів: {path.name}")
    cases = load_queries(path)
    expected_files = {source for source, _, _ in documents.load_documents()}
    if not 12 <= len(cases) <= 15 or any(c["expected"] and c["expected"] not in expected_files for c in cases):
        raise ValueError("Потрібно 12–15 запитів з дійсними файлами у полі expected.")

    base_size = documents.CHUNK_SIZE
    alternative_size = 360 if base_size != 360 else 600
    all_results = {"top_k": TOP_K, "runs": {}}
    for size in (base_size, alternative_size):
        chunks = documents.load_chunks(size=size)
        vectors = embeddings.embed_passages([chunk.text for chunk in chunks])
        semantic = index.build(chunks, vectors, embeddings.MODEL_NAME)
        words = keyword.build(chunks)
        raw = evaluate(cases, semantic, words, "unfiltered")
        filtered = evaluate(cases, semantic, words, "filtered")
        print(f"\nРозмір {size}: {len(chunks)} фрагментів")
        print_metrics(raw, "Без фільтрів")
        print_metrics(filtered, "З фільтрами")
        all_results["runs"][str(size)] = {"chunks": len(chunks),
                                          "unfiltered": raw, "filtered": filtered}

        if size == base_size:
            clients = evaluate(cases, semantic, words, "client")
            all_results["calibration"] = calibrate(clients)
            all_results["client_queries"] = clients

    (HERE / "results.local.json").write_text(
        json.dumps(all_results, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
