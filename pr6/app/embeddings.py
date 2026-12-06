"""Локальна модель і префікси, потрібні для пошуку з E5."""

import os
from functools import lru_cache

from . import documents

MODEL_NAME = os.getenv("EMBEDDING_MODEL", "intfloat/multilingual-e5-small")


@lru_cache(maxsize=1)
def get_model():
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(MODEL_NAME, device="cpu")


def encode(texts, kind):
    prefix = f"{kind}: " if "e5" in MODEL_NAME.lower() else ""
    return get_model().encode(
        [prefix + text for text in texts], normalize_embeddings=True,
        convert_to_numpy=True, show_progress_bar=False,
    )


def embed_passages(texts):
    if not texts:
        raise ValueError("Немає фрагментів для індексації.")
    return encode(texts, "passage")


def embed_query(text):
    return encode([text], "query")[0]
