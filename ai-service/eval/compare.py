"""Paired comparison of two retrievers or runs on the same questions.

Run from ai-service/:
  python eval/compare.py <run_dir_A> <retriever_A> <run_dir_B> <retriever_B> [metric]

Pairing removes question difficulty from the comparison: we bootstrap the
per-question difference (B - A), which is far less noisy than comparing two
separate means. If the 95% CI excludes 0, B is reliably different from A.
"""
import json
import random
import sys
from pathlib import Path


def load(run_dir: str, retriever: str, metric: str) -> dict[str, float]:
    rows = [json.loads(line) for line in (Path(run_dir) / "per_question.jsonl").open()]
    return {r["id"]: r["metrics"][metric] for r in rows if r["retriever"] == retriever}


def paired(a: dict, b: dict, n: int = 5000, seed: int = 0) -> dict:
    ids = sorted(a)
    if sorted(b) != ids:
        raise ValueError("runs scored different questions")
    diffs = [b[i] - a[i] for i in ids]
    rng = random.Random(seed)
    means = sorted(sum(rng.choices(diffs, k=len(diffs))) / len(diffs) for _ in range(n))
    return {
        "n": len(ids), "mean_a": round(sum(a.values()) / len(a), 4),
        "mean_b": round(sum(b.values()) / len(b), 4),
        "diff": round(sum(diffs) / len(diffs), 4),
        "ci95": [round(means[int(0.025 * n)], 4), round(means[int(0.975 * n) - 1], 4)],
        "b_better": sum(d > 0 for d in diffs), "a_better": sum(d < 0 for d in diffs),
        "ties": sum(d == 0 for d in diffs),
    }


if __name__ == "__main__":
    if len(sys.argv) not in (5, 6):
        sys.exit(__doc__)
    metric = sys.argv[5] if len(sys.argv) == 6 else "mrr"
    a = load(sys.argv[1], sys.argv[2], metric)
    b = load(sys.argv[3], sys.argv[4], metric)
    print(json.dumps({"metric": metric, **paired(a, b)}))
