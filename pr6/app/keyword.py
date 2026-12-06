"""BM25 по тих самих фрагментах і з тими самими фільтрами."""

import re
from dataclasses import dataclass

from rank_bm25 import BM25Okapi

from .index import DEFAULT_TOP_K, Hit, matching_positions

WORDS = re.compile(r"[^\W_]+(?:['-][^\W_]+)*")
PUNCTUATION = str.maketrans({"ʼ": "'", "’": "'", "–": "-", "‑": "-"})


@dataclass
class KeywordIndex:
    chunks: list
    words: list[set[str]]
    bm25: BM25Okapi


def tokenize(text):
    return WORDS.findall(text.casefold().translate(PUNCTUATION))


def build(chunks):
    corpus = [tokenize(chunk.text) for chunk in chunks]
    return KeywordIndex(chunks, [set(words) for words in corpus], BM25Okapi(corpus))


def search(index, query, top_k=DEFAULT_TOP_K, filters=None):
    words = sorted(set(tokenize(query)))
    positions = [i for i in matching_positions(index.chunks, filters)
                 if index.words[i].intersection(words)]
    if not positions:
        return []
    scores = index.bm25.get_batch_scores(words, positions)
    pairs = sorted(zip(positions, scores), key=lambda pair: -pair[1])
    return [Hit(index.chunks[i], float(score)) for i, score in pairs[:top_k]]
