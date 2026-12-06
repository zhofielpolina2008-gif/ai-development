"""Відбір фрагментів і підготовка контексту для помічника."""

import math
import os
from dataclasses import dataclass

from . import embeddings
from . import index as vector_index
from .documents import Chunk
from .index import Hit, SearchIndex
from .keyword import KeywordIndex

CONTEXT_CHUNKS = int(os.getenv("RAG_CONTEXT_CHUNKS", "4"))
CONTEXT_BUDGET = int(os.getenv("RAG_CONTEXT_BUDGET", "1500"))


@dataclass
class Source:
    ref: int
    chunk: Chunk
    score: float


def retrieve(
    query: str,
    index: SearchIndex,
    keyword_index: KeywordIndex | None,
    filters: dict | None = None,
) -> list[Hit]:
    """Початковий варіант використовує семантичний пошук із ПР5."""
    client_filters = dict(filters or {})
    unknown = client_filters.keys() - vector_index.FILTER_FIELDS
    if unknown:
        raise ValueError(f"Невідомий фільтр: {', '.join(sorted(unknown))}.")

    
    client_filters.update(audience="клієнти", status="чинний")
    vector = embeddings.embed_query(query)
    return vector_index.search(index, vector, filters=client_filters)


def build_context(
    hits: list[Hit], budget: int = CONTEXT_BUDGET, *, limit: int = CONTEXT_CHUNKS
) -> tuple[str, list[Source]]:
    context = ""
    sources = []

    for hit in hits:
        if len(sources) >= limit:
            break

        ref = len(sources) + 1
        meta = hit.chunk.metadata
        title = meta.get("title") or hit.chunk.source
        heading = meta.get("heading") or "Без розділу"
        updated = meta.get("updated") or "дату не вказано"
        fragment = f"[{ref}] {title} › {heading} ({updated})\n{hit.chunk.text}"
        candidate = f"{context}\n\n{fragment}" if context else fragment

        
        if math.ceil(len(candidate) / 3) > budget:
            continue

        context = candidate
        sources.append(Source(ref, hit.chunk, hit.score))

    return context, sources