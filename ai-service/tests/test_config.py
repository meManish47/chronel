import os
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.modules["dotenv"] = MagicMock()  # never load a real .env in tests
from config import load_settings  # noqa: E402


class ConfigTest(unittest.TestCase):
    def load(self, **env):
        with patch.dict(os.environ, env, clear=True):
            return load_settings()

    def test_defaults_match_the_baseline(self):
        s = self.load()
        self.assertEqual((s.chunk_size, s.chunk_overlap), (400, 100))
        self.assertEqual((s.retrieval_top_k, s.rerank_top_k), (10, 5))
        self.assertTrue(s.rerank_enabled)

    def test_env_overrides(self):
        s = self.load(CHUNK_SIZE="800", CHUNK_OVERLAP="0", RERANK_ENABLED="false")
        self.assertEqual((s.chunk_size, s.chunk_overlap), (800, 0))
        self.assertFalse(s.rerank_enabled)

    def test_bad_values_fail_loudly(self):
        for env in ({"CHUNK_SIZE": "0"}, {"CHUNK_SIZE": "x"},
                    {"RERANK_ENABLED": "maybe"}, {"RERANK_TOP_K": "20"}):
            with self.subTest(env=env), self.assertRaises(ValueError):
                self.load(**env)


if __name__ == "__main__":
    unittest.main()
