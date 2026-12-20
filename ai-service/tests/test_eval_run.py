import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from eval import run  # noqa: E402
from eval.retrievers import tokenize  # noqa: E402


class FakeIndex:
    """Stands in for Pinecone: stores records, ranks by shared words."""

    def __init__(self):
        self.ns, self.upserts = {}, 0

    def describe_index_stats(self):
        return {"namespaces": {n: {"vector_count": len(r)} for n, r in self.ns.items()}}

    def delete(self, delete_all, namespace):
        self.ns.pop(namespace, None)

    def upsert_records(self, namespace, records):
        assert len(records) <= 96
        self.upserts += 1
        self.ns.setdefault(namespace, []).extend(records)

    def search(self, namespace, query):
        q = set(tokenize(query["inputs"]["text"]))
        recs = [r for r in self.ns[namespace] if r["doc"] == query["filter"]["doc"]["$eq"]]
        recs.sort(key=lambda r: -len(q & set(tokenize(r["chunk_text"]))))
        return {"result": {"hits": [{"fields": r} for r in recs[:query["top_k"]]]}}


class RunTest(unittest.TestCase):
    def test_end_to_end_with_fake_pinecone(self):
        index = FakeIndex()
        with tempfile.TemporaryDirectory() as tmp:
            args = run.parse_args(["--retrievers", "bm25", "vector", "hybrid",
                                   "--out-dir", tmp, "--run-id", "t"])
            out = run.run(args, dense_index=index)
            config = json.loads((out / "config.json").read_text())
            rows = [json.loads(line) for line in (out / "per_question.jsonl").open()]
            summary = json.loads((out / "summary.json").read_text())

            # namespace is never production's
            self.assertEqual(list(index.ns), ["eval-p1-cs400-ov100"])
            self.assertEqual(len(index.ns["eval-p1-cs400-ov100"]),
                             sum(config["chunks_per_doc"].values()))
            # unanswerable questions are not scored for retrieval
            self.assertEqual(config["questions_scored"], 44)
            self.assertEqual(len(rows), 44 * 3)
            for method in ("bm25", "vector", "hybrid"):
                a = summary[method]["all"]
                self.assertEqual(a["n"], 44)
                self.assertTrue(0 <= a["recall@1"] <= a["recall@5"] <= a["recall@10"] <= 1)
            self.assertTrue(all(len(r["retrieved_chunk_ids"]) <= run.FETCH_K for r in rows))

            # second run with the same chunking reuses the namespace
            before = index.upserts
            run.run(run.parse_args(["--retrievers", "vector", "--out-dir", tmp,
                                    "--run-id", "t2"]), dense_index=index)
            self.assertEqual(index.upserts, before)

    def test_production_namespace_never_used(self):
        self.assertNotIn("__default__", Path(run.__file__).read_text())


if __name__ == "__main__":
    unittest.main()
