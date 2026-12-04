"""Пов’язує пошук з індексом і захищає клієнтську видачу."""

from dataclasses import asdict, dataclass
from time import perf_counter

from . import embeddings, index, keyword
from .index import DEFAULT_TOP_K, SIMILARITY_THRESHOLD


def client_filters(filters):
    unknown = filters.keys() - index.FILTER_FIELDS
    if unknown:
        raise ValueError(f"Невідомий фільтр: {', '.join(sorted(unknown))}.")
    if filters.get("audience", "клієнти") != "клієнти":
        raise PermissionError("Внутрішні матеріали не доступні клієнтам.")
    return {"status": "чинний", **filters, "audience": "клієнти"}


def pack_hits(hits):
    return [{**asdict(hit.chunk), "score": hit.score} for hit in hits]


@dataclass
class Search:
    semantic: index.SearchIndex
    words: keyword.KeywordIndex

    @classmethod
    def load(cls):
        stored = index.load()
        if stored.model_name != embeddings.MODEL_NAME:
            raise ValueError("Індекс збудовано іншою моделлю. Запустіть python ingest.py.")
        embeddings.get_model()
        return cls(stored, keyword.build(stored.chunks))

    def status(self):
        return {"ready": True, "chunks": len(self.semantic.chunks),
                "documents": len({c.source for c in self.semantic.chunks}),
                "model": self.semantic.model_name}

    def run(self, query, mode, top_k, threshold, filters):
        result = {"semantic": None, "keyword": None, "elapsed": {}}
        if mode in {"semantic", "both"}:
            started = perf_counter()
            vector = embeddings.embed_query(query)
            hits = index.search(self.semantic, vector, top_k, filters, threshold)
            result["elapsed"]["semantic"] = perf_counter() - started
            result["semantic"] = pack_hits(hits)
        if mode in {"keyword", "both"}:
            started = perf_counter()
            hits = keyword.search(self.words, query, top_k, filters)
            result["elapsed"]["keyword"] = perf_counter() - started
            result["keyword"] = pack_hits(hits)
        return result
