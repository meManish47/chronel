"""Local retrievers used by the eval: BM25 (keyword) and RRF fusion.

Dense retrieval goes through Pinecone, like production, in eval/run.py.
"""
import math
import re
from collections import Counter


def tokenize(text: str) -> list[str]:
    # keep decimals whole: "0.95" is one token, not "0" and "95"
    return re.findall(r"\d+(?:\.\d+)?|\w+", text.lower())


class BM25:
    """Okapi BM25 over a fixed list of chunks.

    A chunk scores high when it contains the query's words often (tf), when
    those words are rare across chunks (idf), and it is not overly long (b).
    """

    def __init__(self, chunks: list[str], k1: float = 1.5, b: float = 0.75):
        self.chunks, self.k1, self.b = chunks, k1, b
        self.tfs = [Counter(tokenize(c)) for c in chunks]
        self.lens = [sum(tf.values()) for tf in self.tfs]
        self.avg_len = sum(self.lens) / len(chunks) if chunks else 0.0
        df = Counter(word for tf in self.tfs for word in tf)
        n = len(chunks)
        self.idf = {w: math.log(1 + (n - d + 0.5) / (d + 0.5)) for w, d in df.items()}

    def scores(self, query: str) -> list[float]:
        terms = tokenize(query)
        out = []
        for tf, length in zip(self.tfs, self.lens):
            s = 0.0
            norm = self.k1 * (1 - self.b + self.b * length / self.avg_len)
            for t in terms:
                f = tf.get(t, 0)
                if f:
                    s += self.idf[t] * f * (self.k1 + 1) / (f + norm)
            out.append(s)
        return out

    def search(self, query: str, k: int) -> list[int]:
        """Indices of the top-k chunks with a non-zero score."""
        scores = self.scores(query)
        order = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
        return [i for i in order[:k] if scores[i] > 0]


def rrf(rankings: list[list], k: int, c: int = 60) -> list:
    """Reciprocal rank fusion: score = sum of 1 / (c + rank) across lists.

    Uses only ranks, not raw scores, so it can merge BM25 and vector results
    whose scores are on different scales. c=60 is the value from the paper.
    """
    score: dict = {}
    for ranking in rankings:
        for rank, chunk in enumerate(ranking, start=1):
            score[chunk] = score.get(chunk, 0.0) + 1 / (c + rank)
    return sorted(score, key=score.get, reverse=True)[:k]
