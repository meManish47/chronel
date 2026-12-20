import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from eval.metrics import bootstrap_ci, coverage, covers, recall_at_budget, score_retrieval  # noqa: E402
from eval.compare import paired  # noqa: E402
from eval.retrievers import BM25, rrf  # noqa: E402

QUOTE = "the curve becomes fatter or skinnier depending on sigma"


class CoverageTest(unittest.TestCase):
    def test_full_partial_and_none(self):
        self.assertEqual(coverage(QUOTE, "Note: " + QUOTE.upper() + " here."), 1.0)
        # a chunk border cut the quote roughly in half
        self.assertTrue(covers(QUOTE, "... the curve becomes fatter or skinnier"))
        self.assertFalse(covers(QUOTE, "the curve depends on mu"))

    def test_scattered_single_words_do_not_count(self):
        scattered = "sigma the on depending skinnier or fatter becomes curve"
        self.assertEqual(coverage(QUOTE, scattered), 0.0)

    def test_short_quotes(self):
        self.assertTrue(covers("0.95 0.72 0.54", "Faith 0.95 0.72 0.54 x"))
        self.assertFalse(covers("0.95 0.72 0.54", "0.95 0.73 0.54"))


class ScoreRetrievalTest(unittest.TestCase):
    def test_metrics(self):
        ev = ["alpha beta gamma delta", "one two three four"]
        chunks = ["noise", "x alpha beta gamma delta", "noise", "one two three four"]
        s = score_retrieval(ev, chunks, ks=(1, 2, 4))
        self.assertEqual(s["evidence_ranks"], [2, 4])
        self.assertEqual(s["mrr"], 0.5)
        self.assertEqual((s["recall@1"], s["recall@2"], s["recall@4"]), (0.0, 0.5, 1.0))
        self.assertEqual((s["hit@1"], s["hit@2"]), (0.0, 1.0))

    def test_nothing_found(self):
        s = score_retrieval(["alpha beta gamma"], ["nope"], ks=(5,))
        self.assertEqual((s["mrr"], s["recall@5"], s["hit@5"]), (0.0, 0.0, 0.0))

    def test_unanswerable_rejected(self):
        with self.assertRaises(ValueError):
            score_retrieval([], ["x"])


class BudgetAndCITest(unittest.TestCase):
    def test_budget_limits_chunks(self):
        ranks = [1, 3]
        self.assertEqual(recall_at_budget(ranks, [400] * 5, 1000), 0.5)  # 2 chunks fit
        self.assertEqual(recall_at_budget(ranks, [400] * 5, 1200), 1.0)  # 3 fit
        self.assertEqual(recall_at_budget([1], [5000], 1000), 1.0)  # first always used
        self.assertEqual(recall_at_budget([None], [10], 1000), 0.0)

    def test_ci_contains_mean_and_narrows(self):
        vals = [1.0] * 30 + [0.0] * 14
        lo, hi = bootstrap_ci(vals)
        self.assertLess(lo, sum(vals) / len(vals))
        self.assertGreater(hi, sum(vals) / len(vals))
        lo4, hi4 = bootstrap_ci(vals * 4)
        self.assertLess(hi4 - lo4, hi - lo)


class PairedTest(unittest.TestCase):
    def test_consistent_small_gain_is_detected(self):
        a = {str(i): 0.5 for i in range(40)}
        b = {str(i): 0.5 + (0.1 if i % 2 else 0.0) for i in range(40)}
        r = paired(a, b)
        self.assertAlmostEqual(r["diff"], 0.05)
        self.assertGreater(r["ci95"][0], 0)  # CI excludes 0
        self.assertEqual((r["b_better"], r["ties"]), (20, 20))

    def test_mismatched_questions_rejected(self):
        with self.assertRaises(ValueError):
            paired({"a": 1.0}, {"b": 1.0})


class BM25Test(unittest.TestCase):
    chunks = ["the cat sat on the mat", "dogs chase cats", "stock market prices fell",
              "the the the the the"]

    def test_ranks_matching_chunk_first(self):
        bm = BM25(self.chunks)
        self.assertEqual(bm.search("market prices", 2), [2])

    def test_rare_words_beat_common_ones(self):
        s = BM25(self.chunks).scores("the mat")
        self.assertEqual(max(range(4), key=s.__getitem__), 0)

    def test_no_match_returns_nothing(self):
        self.assertEqual(BM25(self.chunks).search("zebra", 3), [])


class RRFTest(unittest.TestCase):
    def test_agreement_wins(self):
        # "b" is 2nd in both lists, so it beats "a" and "c" (each first once)
        self.assertEqual(rrf([["a", "b"], ["c", "b"]], k=3)[0], "b")

    def test_k_and_dedup(self):
        self.assertEqual(sorted(rrf([["a", "b"], ["b", "a"]], k=5)), ["a", "b"])
        self.assertEqual(len(rrf([["a", "b", "c"]], k=2)), 2)


if __name__ == "__main__":
    unittest.main()
