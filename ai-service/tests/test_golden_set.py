import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from eval.golden.validate import load_questions, validate  # noqa: E402


class GoldenSetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.questions = load_questions()

    def test_golden_set_is_valid(self):
        self.assertEqual(validate(self.questions), [])

    def test_validator_catches_problems(self):
        q = self.questions
        broken = copy.deepcopy(q[0])
        broken["evidence"] = ["a quote that is not in the paper"]
        dup = copy.deepcopy(q[1])
        unans = copy.deepcopy(next(x for x in q if x["type"] == "unanswerable"))
        unans["evidence"] = [q[0]["evidence"][0]]
        no_ev = copy.deepcopy(q[2])
        no_ev["evidence"] = []
        other_doc = {**copy.deepcopy(q[0]), "id": "x", "doc": "selfrag"}
        errors = validate([broken, q[1], dup, unans, no_ev, other_doc])
        self.assertEqual(len(errors), 5, errors)


if __name__ == "__main__":
    unittest.main()
