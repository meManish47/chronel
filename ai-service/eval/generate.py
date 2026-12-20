"""Answer + judge eval: generate answers with the production prompt and
model, then score faithfulness, refusals and correctness with an LLM judge.

Run from ai-service/:
  python eval/generate.py --calibrate                 # check the judge first
  python eval/generate.py --retriever hybrid --rerank # full run (52 questions)
  python eval/generate.py --retriever vector --no-paragraphs --limit 10

Answers go to eval/results/<run_id>/ as answers.jsonl and summary.json.
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from eval.golden.validate import load_questions  # noqa: E402
from eval.judge import build_judge_messages, parse_verdict, score_verdict  # noqa: E402
from eval.llm import LLM  # noqa: E402
from eval.metrics import bootstrap_ci  # noqa: E402
from eval.retrievers import BM25  # noqa: E402
from eval.run import GOLDEN, HERE, PineconeDense, build_chunks, git_sha, retrieve  # noqa: E402
from services.prompts import CONTEXT_SEPARATOR, build_answer_prompt  # noqa: E402

ANSWER_MODEL = "openai/gpt-oss-120b"  # production default (config.py)
JUDGE_MODEL = "qwen/qwen3.8-27b"       # different family from the generator
CONTEXT_CHUNKS = 5                     # production sends RERANK_TOP_K = 5 chunks


def judge(llm: LLM, context: str, q: dict, answer: str) -> dict:
    msgs = build_judge_messages(context, q["question"], q["reference_answer"], answer)
    last = None
    for attempt in range(2):  # one retry with a fresh sample if JSON is malformed
        text = llm.chat(JUDGE_MODEL, msgs, temperature=0, seed=attempt)
        try:
            return parse_verdict(text)
        except ValueError as e:
            last = e
    raise last


def calibrate(llm: LLM) -> int:
    qs = {q["id"]: q for q in load_questions(GOLDEN)}
    rows = [json.loads(line) for line in (HERE / "golden" / "judge_calibration.jsonl").open()]
    failures = 0
    for c in rows:
        q = qs[c["qid"]]
        s = score_verdict(judge(llm, "\n\n".join(q["evidence"]), q, c["answer"]), True)
        e, f = c["expect"], s["faithfulness"]
        ok = s["refused"] == e["refused"]
        if "min_faithfulness" in e:
            ok &= f is not None and f >= e["min_faithfulness"]
        if "max_faithfulness" in e:
            ok &= f is not None and f <= e["max_faithfulness"]
        failures += not ok
        print(f"{'PASS' if ok else 'FAIL'} {c['id']} faithfulness={f} refused={s['refused']} "
              f"unsupported={s['unsupported_claims']}")
    print(f"{len(rows) - failures}/{len(rows)} calibration cases passed")
    return failures


def summarize(rows: list[dict]) -> dict:
    ans = [r for r in rows if r["type"] != "unanswerable"]
    unans = [r for r in rows if r["type"] == "unanswerable"]
    faith = [r["scores"]["faithfulness"] for r in rows if r["scores"]["faithfulness"] is not None]
    fully = [float(f == 1.0) for f in faith]
    correct = [{"correct": 1.0, "partial": 0.5}.get(r["scores"]["correctness"], 0.0) for r in ans]

    def rate(rs, key):
        vals = [float(r["scores"][key]) for r in rs]
        return {"rate": round(sum(vals) / len(vals), 4) if vals else None,
                "ci95": bootstrap_ci(vals), "n": len(vals)}
    return {
        "faithfulness_mean": {"value": round(sum(faith) / len(faith), 4) if faith else None,
                              "ci95": bootstrap_ci(faith), "n": len(faith)},
        "fully_faithful_share": {"value": round(sum(fully) / len(fully), 4) if fully else None,
                                 "ci95": bootstrap_ci(fully)},
        "correctness_score": {"value": round(sum(correct) / len(correct), 4),
                              "ci95": bootstrap_ci(correct), "n": len(correct),
                              "counts": {k: sum(r["scores"]["correctness"] == k for r in ans)
                                         for k in ("correct", "partial", "incorrect", "n/a")}},
        "refusal_on_unanswerable": rate(unans, "refused"),
        "false_refusal_on_answerable": rate(ans, "refused"),
    }


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--calibrate", action="store_true")
    p.add_argument("--retriever", default="vector", choices=["bm25", "vector", "hybrid"])
    p.add_argument("--chunk-size", type=int, default=400)
    p.add_argument("--overlap", type=int, default=100)
    p.add_argument("--no-paragraphs", dest="paragraphs", action="store_false")
    p.add_argument("--rerank", action="store_true")
    p.add_argument("--rerank-model", default="bge-base", choices=["bge-base", "minilm"])
    p.add_argument("--limit", type=int, help="only the first N questions (smoke test)")
    args = p.parse_args(argv)

    llm = LLM()
    if args.calibrate:
        return 1 if calibrate(llm) else 0

    questions = load_questions(GOLDEN)[: args.limit]
    docs = sorted({q["doc"] for q in questions})
    chunks = {d: build_chunks(d, args.chunk_size, args.overlap, args.paragraphs) for d in docs}
    bm25 = {d: BM25(chunks[d]) for d in docs}
    dense = None
    if args.retriever != "bm25":
        dense = PineconeDense(f"eval-p{int(args.paragraphs)}-cs{args.chunk_size}-ov{args.overlap}")
        dense.ensure_indexed({d: build_chunks(d, args.chunk_size, args.overlap, args.paragraphs)
                              for d in sorted({q["doc"] for q in load_questions(GOLDEN)})})

    rows = []
    for n, q in enumerate(questions, 1):
        ranked = retrieve(args.retriever, q["question"], q["doc"], chunks[q["doc"]],
                          bm25[q["doc"]], dense, args.rerank, args.rerank_model)
        context_chunks = [chunks[q["doc"]][i] for i in ranked[:CONTEXT_CHUNKS]]
        prompt = build_answer_prompt(context_chunks, q["question"])
        answer = llm.chat(ANSWER_MODEL, [{"role": "user", "content": prompt}],
                          temperature=0.3, reasoning_effort="low", seed=0)
        verdict = judge(llm, CONTEXT_SEPARATOR.join(context_chunks), q, answer)
        scores = score_verdict(verdict, q["type"] != "unanswerable")
        rows.append({"id": q["id"], "doc": q["doc"], "type": q["type"],
                     "context_chunk_ids": ranked[:CONTEXT_CHUNKS], "answer": answer,
                     "verdict": verdict, "scores": scores})
        print(f"[{n}/{len(questions)}] {q['id']:11} faith={scores['faithfulness']} "
              f"refused={scores['refused']} correct={scores['correctness']}", flush=True)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    run_id = (f"{stamp}-answers-{args.retriever}-cs{args.chunk_size}-ov{args.overlap}"
              f"-p{int(args.paragraphs)}" + (f"-rr-{args.rerank_model}" if args.rerank else ""))
    out = HERE / "results" / run_id
    out.mkdir(parents=True)
    all_qs = load_questions(GOLDEN)
    config = {"run_id": run_id, "created_at": datetime.now(timezone.utc).isoformat(),
              "git_sha": git_sha(), "answer_model": ANSWER_MODEL, "judge_model": JUDGE_MODEL,
              "answer_params": {"temperature": 0.3, "reasoning_effort": "low", "seed": 0},
              "context_chunks": CONTEXT_CHUNKS, **{k: v for k, v in vars(args).items()
                                                  if k != "calibrate"},
              "golden_review": {s: sum(q["review"] == s for q in all_qs)
                                for s in ("draft", "approved")},
              "llm_calls": llm.calls, "llm_cache_hits": llm.cache_hits,
              "llm_tokens": llm.tokens}
    (out / "config.json").write_text(json.dumps(config, indent=2) + "\n")
    (out / "answers.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n"
                                               for r in rows))
    (out / "summary.json").write_text(json.dumps(summarize(rows), indent=2) + "\n")
    print(json.dumps(summarize(rows), indent=2))
    print(f"saved to {out}")
    return 0


if __name__ == "__main__":
    from eval.llm import DailyLimitError
    try:
        sys.exit(main())
    except DailyLimitError as e:
        sys.exit(f"stopped: {e}")
