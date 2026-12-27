"""Search in the project documentation: the "R" (retrieval) of RAG.

The assistant calls this when a visitor asks how or why (method, data, results, monitoring).
The best few pieces of documentation go back to the language model, which answers from them.

Method: BM25, the classic keyword ranking of search engines, written out here in ~40 lines.
Why not embeddings (vector search): the collection is small (~40 pieces, ~33k characters), BM25
needs no extra AI service, no key and costs nothing, and its results are easy to explain. The
docs are partly English (README) and partly Polish, so the assistant is told to search with
keywords in both languages. Polish inflection ("prognoza", "prognozy", "prognozie") is handled
crudely: every word is cut to its first 6 letters before matching.
"""

import json
import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

KNOWLEDGE_FILE = Path(__file__).parent / "knowledge.json"
STEM = 6
STOPWORDS = {
    # Polish and English words too common to tell documents apart
    "i", "w", "z", "na", "do", "nie", "się", "to", "jest", "że", "o", "a", "od", "po", "jak",
    "czy", "co", "dla", "przy", "bo", "ale", "the", "an", "of", "and", "or", "in", "on",
    "is", "for", "with", "by", "at", "it", "as", "are", "be", "this", "that",
}


def tokens(text: str) -> list[str]:
    words = re.findall(r"[0-9a-ząćęłńóśźż]+", text.lower())
    return [w[:STEM] for w in words if w not in STOPWORDS and len(w) > 1]


class Index:
    """BM25 over the chunks (k1 and b: the usual defaults)."""

    def __init__(self, chunks: list[dict], k1: float = 1.5, b: float = 0.75):
        self.chunks = chunks
        self.k1, self.b = k1, b
        self.docs = [Counter(tokens(f"{c['title']} {c['text']}")) for c in chunks]
        self.lengths = [sum(d.values()) for d in self.docs]
        self.avg_len = sum(self.lengths) / max(len(self.docs), 1)
        df = Counter(t for d in self.docs for t in d)
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def search(self, query: str, k: int = 4) -> list[dict]:
        q = set(tokens(query))
        scores = []
        for i, doc in enumerate(self.docs):
            s = 0.0
            norm = self.k1 * (1 - self.b + self.b * self.lengths[i] / self.avg_len)
            for t in q & doc.keys():
                tf = doc[t]
                s += self.idf[t] * tf * (self.k1 + 1) / (tf + norm)
            if s > 0:
                scores.append((s, i))
        scores.sort(reverse=True)
        return [self.chunks[i] | {"score": round(s, 2)} for s, i in scores[:k]]


@lru_cache(maxsize=1)
def index() -> Index:
    return Index(json.loads(KNOWLEDGE_FILE.read_text(encoding="utf-8"))["chunks"])
