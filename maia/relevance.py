"""Ranking short texts (remembered facts) by relevance to a query, with BM25.

Pure Python and no dependencies: the texts are a few hundred one-line facts at most,
so a fresh index per query costs microseconds.
"""

from __future__ import annotations

import math
import re
from collections import Counter

K1 = 1.5  # how quickly repeated words stop adding weight
B = 0.75  # how much longer texts are penalised

# Words too common to say what a text is about.
STOPWORDS = frozenset(
    """a an and are as at be but by can do does for from has have he her his how i if in
    into is it its just me my no not of on or our she so that the their them then there
    these they this to too up us was we what when where which who why will with would you
    your user users assistant uses use""".split()
)


def tokens(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [_stem(w) for w in words if w not in STOPWORDS and len(w) > 1]


def _stem(word: str) -> str:
    """A light stem so "cats"/"cat" and "baking"/"bake" meet; not a real stemmer."""
    for suffix in ("ing", "es", "ed", "s"):
        if len(word) > len(suffix) + 2 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def bm25(docs: list[str], query: str) -> list[float]:
    """A BM25 score for each of ``docs`` against ``query`` (0 when no word is shared)."""
    toks = [tokens(d) for d in docs]
    n = len(docs)
    if n == 0:
        return []
    avg = sum(len(t) for t in toks) / n or 1.0
    df = Counter(w for t in toks for w in set(t))
    terms = set(tokens(query))
    scores = []
    for t in toks:
        tf = Counter(t)
        score = 0.0
        for w in terms & tf.keys():
            idf = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
            f = tf[w]
            score += idf * f * (K1 + 1) / (f + K1 * (1 - B + B * len(t) / avg))
        scores.append(score)
    return scores


def pick(texts: list[str], query: str, budget: int, cost) -> list[int]:
    """Indices of the texts to keep within ``budget``: most relevant first, then newest.

    ``cost(text)`` is what a text uses of the budget. Texts that share no word with the
    query rank by age (newest first), so with no query this is plain newest-first.
    Returns indices in their original order, so the kept texts read as they were stored.
    """
    scores = bm25(texts, query) if query.strip() else [0.0] * len(texts)
    order = sorted(range(len(texts)), key=lambda i: (scores[i], i), reverse=True)
    kept, used = [], 0
    for i in order:
        c = cost(texts[i])
        if used + c <= budget:
            kept.append(i)
            used += c
    return sorted(kept)
