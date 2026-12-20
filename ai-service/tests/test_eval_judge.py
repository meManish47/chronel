import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from eval.judge import parse_verdict, score_verdict  # noqa: E402
from eval.llm import LLM, DailyLimitError  # noqa: E402

GOOD = {"claims": [{"text": "a", "supported": True}, {"text": "b", "supported": False}],
        "refused": False, "correctness": "partial"}


class ParseTest(unittest.TestCase):
    def test_extracts_json_after_thinking(self):
        text = "<think>{not json}</think>Sure:\n```json\n" + json.dumps(GOOD) + "\n```"
        self.assertEqual(parse_verdict(text)["correctness"], "partial")

    def test_rejects_malformed(self):
        for bad in ("no json here", '{"claims": "x", "refused": false, "correctness": "correct"}',
                    json.dumps({**GOOD, "correctness": "maybe"}),
                    json.dumps({**GOOD, "claims": [{"text": "a", "supported": "yes"}]})):
            with self.assertRaises(ValueError):
                parse_verdict(bad)


class ScoreTest(unittest.TestCase):
    def test_scores(self):
        s = score_verdict(parse_verdict(json.dumps(GOOD)), answerable=True)
        self.assertEqual((s["faithfulness"], s["unsupported_claims"]), (0.5, ["b"]))
        self.assertTrue(s["refusal_ok"])

    def test_refusals(self):
        refusal = {"claims": [], "refused": True, "correctness": "n/a"}
        self.assertIsNone(score_verdict(refusal, answerable=False)["faithfulness"])
        self.assertTrue(score_verdict(refusal, answerable=False)["refusal_ok"])
        self.assertFalse(score_verdict(refusal, answerable=True)["refusal_ok"])


class FakeClient:
    def __init__(self, fail_times=0):
        self.n, self.fail_times = 0, fail_times
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kw):
        self.n += 1
        if self.n <= self.fail_times:
            raise RuntimeError("Error code: 429 - Please try again in 10ms")
        msg = SimpleNamespace(content=f"reply {self.n}")
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)],
                               usage=SimpleNamespace(total_tokens=7))


class LLMCacheTest(unittest.TestCase):
    def test_cache_and_backoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeClient(fail_times=2)
            llm = LLM(client=fake, cache_dir=Path(tmp))
            msgs = [{"role": "user", "content": "hi"}]
            first = llm.chat("m", msgs, temperature=0)
            self.assertEqual(llm.chat("m", msgs, temperature=0), first)  # cached
            self.assertNotEqual(llm.chat("m", msgs, temperature=1), first)  # new params
            self.assertEqual((llm.calls, llm.cache_hits, llm.tokens), (2, 1, 14))

    def test_other_errors_are_not_retried(self):
        class Boom(FakeClient):
            def create(self, **kw):
                self.n += 1
                raise RuntimeError("401 invalid key")
        fake = Boom()
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(RuntimeError):
            LLM(client=fake, cache_dir=Path(tmp)).chat("m", [])
        self.assertEqual(fake.n, 1)

    def test_daily_limit_stops_immediately(self):
        class Daily(FakeClient):
            def create(self, **kw):
                self.n += 1
                raise RuntimeError("429 limit on requests per day (RPD). Try again in 14m24s")
        fake = Daily()
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(DailyLimitError) as ctx:
            LLM(client=fake, cache_dir=Path(tmp)).chat("m", [])
        self.assertEqual(fake.n, 1)
        self.assertIn("14m24s", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
