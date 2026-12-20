"""Retrieval eval: chunk the corpus, retrieve for every golden question,
score against gold evidence, and save raw results.

Run from ai-service/:
  python eval/run.py --retrievers bm25                 # free, no API keys
  python eval/run.py --retrievers bm25 vector hybrid   # needs PINECONE_API_KEY
  python eval/run.py --chunk-size 800 --rerank         # sweep a setting

Each run writes eval/results/<run_id>/ with config.json, per_question.jsonl
and summary.json. Vector search uses its own Pinecone namespace per chunking
config ("eval-..."), never the production namespace.
"""
import argparse
import hashlib
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from eval.golden.validate import PDF_DIR, load_questions  # noqa: E402
from eval.metrics import bootstrap_ci, mean, recall_at_budget, score_retrieval  # noqa: E402
from eval.retrievers import BM25, rrf  # noqa: E402
from services.chunking_service import chunk_text  # noqa: E402
from services.pdf_service import extract_text_from_pdf_bytes  # noqa: E402

HERE = Path(__file__).parent
GOLDEN = HERE / "golden" / "questions.jsonl"
KS = (1, 3, 5, 10)
FETCH_K = 10  # candidates per question; same as RETRIEVAL_TOP_K in production
BUDGETS = (1000, 2000)  # characters of context; 2000 = production's 5 x 400


def build_chunks(doc: str, size: int, overlap: int, paragraphs: bool) -> list[str]:
    text = extract_text_from_pdf_bytes((PDF_DIR / f"{doc}.pdf").read_bytes(), paragraphs)
    return [c.strip() for c in chunk_text(text, size, overlap) if c.strip()]


class PineconeDense:
    """Dense search through Pinecone's hosted embeddings, like production."""

    def __init__(self, namespace: str, index=None):
        if index is None:
            from db.pinecone_client import index  # needs PINECONE_API_KEY
        self.index, self.namespace = index, namespace

    def ensure_indexed(self, chunks_by_doc: dict[str, list[str]]) -> None:
        expected = sum(map(len, chunks_by_doc.values()))
        if self._count() == expected:
            return
        if self._count():
            self.index.delete(delete_all=True, namespace=self.namespace)
        records = [{"id": f"{doc}-{i}", "text": c, "chunk_text": c, "doc": doc, "chunk_id": i}
                   for doc, chunks in chunks_by_doc.items() for i, c in enumerate(chunks)]
        for start in range(0, len(records), 96):  # Pinecone's batch limit
            self._retry(lambda: self.index.upsert_records(
                namespace=self.namespace, records=records[start:start + 96]))
        for _ in range(60):  # upserts become searchable after a short delay
            if self._count() == expected:
                return
            time.sleep(2)
        raise RuntimeError(f"{self.namespace}: expected {expected} vectors, got {self._count()}")

    def search(self, query: str, doc: str, k: int) -> list[int]:
        res = self._retry(lambda: self.index.search(namespace=self.namespace, query={
            "inputs": {"text": query}, "filter": {"doc": {"$eq": doc}}, "top_k": k}))
        return [int(h["fields"]["chunk_id"]) for h in res["result"]["hits"]]

    def _count(self) -> int:
        ns = self.index.describe_index_stats().get("namespaces", {}).get(self.namespace)
        return int(ns["vector_count"]) if ns else 0

    @staticmethod
    def _retry(call, attempts: int = 5):
        for i in range(attempts):
            try:
                return call()
            except Exception as e:  # free tier: back off on rate limits
                if "429" not in str(e) or i == attempts - 1:
                    raise
                time.sleep(2 ** i * 5)


def retrieve(method, question, doc, chunks, bm25, dense, rerank, rerank_model="bge-base"):
    if method == "bm25":
        ranked = bm25.search(question, FETCH_K)
    elif method == "vector":
        ranked = dense.search(question, doc, FETCH_K)
    elif method == "hybrid":
        ranked = rrf([dense.search(question, doc, FETCH_K), bm25.search(question, FETCH_K)],
                     k=FETCH_K)
    else:
        raise ValueError(method)
    if rerank and ranked:
        from services.reranker import rerank_chunks
        texts, _ = rerank_chunks(question, [chunks[i] for i in ranked], rerank_model, len(ranked))
        position = {chunks[i]: i for i in ranked}
        ranked = [position[t] for t in texts]
    return ranked


def summarize(rows: list[dict]) -> dict:
    def block(rs):
        keys = (["mrr"] + [f"{m}@{k}" for m in ("recall", "hit") for k in KS]
                + [f"recall@{b}c" for b in BUDGETS])
        ci = {k: bootstrap_ci([r["metrics"][k] for r in rs])
              for k in ("mrr", "recall@5", "recall@2000c")}
        return {"n": len(rs), **{k: mean([r["metrics"] for r in rs], k) for k in keys},
                "ci95": ci,
                "latency_ms_p50": sorted(r["latency_ms"] for r in rs)[len(rs) // 2]}
    out = {}
    for method in sorted({r["retriever"] for r in rows}):
        rs = [r for r in rows if r["retriever"] == method]
        out[method] = {"all": block(rs),
                       "by_type": {t: block([r for r in rs if r["type"] == t])
                                   for t in sorted({r["type"] for r in rs})},
                       "by_doc": {d: block([r for r in rs if r["doc"] == d])
                                  for d in sorted({r["doc"] for r in rs})}}
    return out


def git_sha() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True).strip()
    except Exception:
        return "unknown"


def run(args, dense_index=None) -> Path:
    questions = [q for q in load_questions(GOLDEN) if q["type"] != "unanswerable"]
    docs = sorted({q["doc"] for q in questions})
    chunks = {d: build_chunks(d, args.chunk_size, args.overlap, args.paragraphs) for d in docs}
    bm25 = {d: BM25(chunks[d]) for d in docs}
    dense = None
    if {"vector", "hybrid"} & set(args.retrievers):
        ns = f"eval-p{int(args.paragraphs)}-cs{args.chunk_size}-ov{args.overlap}"
        dense = PineconeDense(ns, dense_index)
        dense.ensure_indexed(chunks)

    rows = []
    for method in args.retrievers:
        for q in questions:
            t0 = time.perf_counter()
            ranked = retrieve(method, q["question"], q["doc"], chunks[q["doc"]],
                              bm25[q["doc"]], dense, args.rerank, args.rerank_model)
            ms = round((time.perf_counter() - t0) * 1000, 1)
            texts = [chunks[q["doc"]][i] for i in ranked]
            m = score_retrieval(q["evidence"], texts, KS)
            for b in BUDGETS:
                m[f"recall@{b}c"] = recall_at_budget(m["evidence_ranks"], list(map(len, texts)), b)
            rows.append({"id": q["id"], "doc": q["doc"], "type": q["type"],
                         "retriever": method, "retrieved_chunk_ids": ranked,
                         "latency_ms": ms, "metrics": m})

    golden_bytes = GOLDEN.read_bytes()
    all_qs = load_questions(GOLDEN)
    config = {
        "run_id": args.run_id, "created_at": datetime.now(timezone.utc).isoformat(),
        "git_sha": git_sha(), "retrievers": args.retrievers, "chunk_size": args.chunk_size,
        "chunk_overlap": args.overlap, "preserve_paragraphs": args.paragraphs,
        "rerank": args.rerank, "rerank_model": args.rerank_model if args.rerank else None,
        "fetch_k": FETCH_K,
        "chunks_per_doc": {d: len(c) for d, c in chunks.items()},
        "golden_sha256": hashlib.sha256(golden_bytes).hexdigest(),
        "golden_review": {s: sum(q["review"] == s for q in all_qs) for s in ("draft", "approved")},
        "questions_scored": len(questions),
    }
    out = Path(args.out_dir) / args.run_id
    out.mkdir(parents=True, exist_ok=False)
    (out / "config.json").write_text(json.dumps(config, indent=2) + "\n")
    (out / "per_question.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (out / "summary.json").write_text(json.dumps(summarize(rows), indent=2) + "\n")
    return out


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--retrievers", nargs="+", default=["bm25"],
                   choices=["bm25", "vector", "hybrid"])
    p.add_argument("--chunk-size", type=int, default=400)
    p.add_argument("--overlap", type=int, default=100)
    p.add_argument("--no-paragraphs", dest="paragraphs", action="store_false")
    p.add_argument("--rerank", action="store_true")
    p.add_argument("--rerank-model", default="bge-base", choices=["bge-base", "minilm"])
    p.add_argument("--run-id")
    p.add_argument("--out-dir", default=str(HERE / "results"))
    args = p.parse_args(argv)
    if not args.run_id:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        args.run_id = (f"{stamp}-{'+'.join(args.retrievers)}-cs{args.chunk_size}"
                       f"-ov{args.overlap}-p{int(args.paragraphs)}"
                       + (f"-rr-{args.rerank_model}" if args.rerank else ""))
    return args


if __name__ == "__main__":
    out = run(parse_args())
    summary = json.loads((out / "summary.json").read_text())
    for method, s in summary.items():
        a = s["all"]
        ci = a["ci95"]
        print(f"{method:7} n={a['n']} recall@5={a['recall@5']:.3f} "
              f"recall@2000c={a['recall@2000c']:.3f} {ci['recall@2000c']} "
              f"mrr={a['mrr']:.3f} {ci['mrr']}")
    print(f"saved to {out}")
