"""Retrieval metrics against gold evidence quotes.

Gold evidence is stored as quotes, not chunk ids, so the same golden set
works for any chunking. A retrieved chunk "covers" a quote when it contains
most of the quote's words, in order (quotes can straddle chunk borders).
"""
import re
from difflib import SequenceMatcher

COVER_THRESHOLD = 0.5  # share of the quote's words that must be in one chunk


def words(text: str) -> list[str]:
    # keep decimals whole: "0.95" is one token, not "0" and "95"
    return re.findall(r"\d+(?:\.\d+)?|\w+", text.lower())


def coverage(quote: str, chunk: str) -> float:
    """Share of the quote's words found in the chunk as contiguous runs."""
    q, c = words(quote), words(chunk)
    if not q:
        return 0.0
    min_run = min(3, len(q))  # ignore stray single-word matches
    blocks = SequenceMatcher(None, q, c, autojunk=False).get_matching_blocks()
    return sum(b.size for b in blocks if b.size >= min_run) / len(q)


def covers(quote: str, chunk: str) -> bool:
    return coverage(quote, chunk) >= COVER_THRESHOLD


def score_retrieval(evidence: list[str], chunks: list[str], ks=(1, 3, 5, 10)) -> dict:
    """Per-question metrics for a ranked list of chunks.

    recall@k: share of evidence quotes covered by the top k chunks.
    hit@k:    1 if any quote is covered in the top k.
    mrr:      1 / rank of the first chunk covering any quote (0 if none).
    """
    if not evidence:
        raise ValueError("retrieval metrics need at least one evidence quote")
    # rank of the first chunk covering each quote (None = never covered)
    first = [next((i + 1 for i, ch in enumerate(chunks) if covers(q, ch)), None)
             for q in evidence]
    found = [r for r in first if r is not None]
    out = {"mrr": 1 / min(found) if found else 0.0, "evidence_ranks": first}
    for k in ks:
        out[f"recall@{k}"] = sum(r is not None and r <= k for r in first) / len(evidence)
        out[f"hit@{k}"] = float(any(r is not None and r <= k for r in first))
    return out


def mean(rows: list[dict], key: str) -> float:
    vals = [r[key] for r in rows]
    return round(sum(vals) / len(vals), 4) if vals else float("nan")
