"""Вектори зберігаються у NumPy, а тексти й метадані — у JSON."""

import json
import os
from dataclasses import asdict, dataclass

import numpy as np

from .documents import ROOT, Chunk

INDEX_DIR = ROOT / "index"
DEFAULT_TOP_K = int(os.getenv("SEARCH_TOP_K", "5"))
_threshold = os.getenv("SIMILARITY_THRESHOLD", "").strip()
SIMILARITY_THRESHOLD = float(_threshold) if _threshold else None
FILTER_FIELDS = {"category", "product", "audience", "status"}


@dataclass
class Hit:
    chunk: Chunk
    score: float


@dataclass
class SearchIndex:
    chunks: list[Chunk]
    vectors: np.ndarray
    model_name: str


def matching_positions(chunks, filters):
    return [i for i, chunk in enumerate(chunks)
            if all(chunk.metadata.get(key) == value for key, value in (filters or {}).items())]


def build(chunks, vectors, model_name):
    vectors = np.asarray(vectors, dtype=np.float32)
    if not chunks or vectors.ndim != 2 or vectors.shape[0] != len(chunks):
        raise ValueError("Кількість векторів не відповідає кількості фрагментів.")
    lengths = np.linalg.norm(vectors, axis=1, keepdims=True)
    if not np.isfinite(lengths).all() or (lengths == 0).any():
        raise ValueError("Індекс містить некоректні вектори.")
    return SearchIndex(chunks, vectors / lengths, model_name)


def save(index, path=INDEX_DIR):
    path.mkdir(parents=True, exist_ok=True)
    np.save(path / "vectors.npy", index.vectors, allow_pickle=False)
    data = {"model": index.model_name, "chunks": [asdict(chunk) for chunk in index.chunks]}
    (path / "metadata.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def load(path=INDEX_DIR):
    data = json.loads((path / "metadata.json").read_text(encoding="utf-8"))
    vectors = np.load(path / "vectors.npy", allow_pickle=False)
    return build([Chunk(**chunk) for chunk in data["chunks"]], vectors, data["model"])


def search(index, query_vector, top_k=DEFAULT_TOP_K, filters=None, threshold=SIMILARITY_THRESHOLD):
    positions = matching_positions(index.chunks, filters)
    if not positions:
        return []
    length = np.linalg.norm(query_vector)
    if query_vector.shape != (index.vectors.shape[1],) or not np.isfinite(length) or length == 0:
        raise ValueError("Вектор запиту несумісний з індексом.")

    scores = np.clip(index.vectors[positions] @ (query_vector / length), -1.0, 1.0)
    order = np.argsort(-scores, kind="stable")[:top_k]
    return [Hit(index.chunks[positions[i]], float(scores[i])) for i in order
            if threshold is None or scores[i] >= threshold]
