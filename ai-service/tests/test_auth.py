"""Service-token tests. Run from ai-service/: python -m unittest discover tests

External clients are stubbed before import, so no .env or network is used.
"""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
for name in ("dotenv", "db.pinecone_client", "db.postgres_client",
             "utils.langfuse_client", "groq", "google", "google.genai"):
    sys.modules[name] = MagicMock()

from fastapi.testclient import TestClient  # noqa: E402
from main import app  # noqa: E402

client = TestClient(app)
ROUTES = [
    ("POST", "/api/pdf/process"), ("DELETE", "/api/pdf/1"), ("POST", "/api/query/"),
    ("POST", "/api/tasks/generate"), ("POST", "/generate-music"),
]
MUSIC = {"total_tasks": 0, "overdue_tasks": 0, "due_soon": 0, "high_priority": 0}


class ServiceTokenTest(unittest.TestCase):
    def test_wrong_or_missing_token_is_401(self):
        with patch.dict(os.environ, {"AI_SERVICE_TOKEN": "right"}):
            for method, url in ROUTES:
                for headers in ({}, {"X-AI-Service-Token": "wrong"}, {"X-AI-Service-Token": ""}):
                    with self.subTest(url=url, headers=headers):
                        self.assertEqual(client.request(method, url, headers=headers).status_code, 401)

    def test_unset_token_fails_closed(self):
        with patch.dict(os.environ, {"AI_SERVICE_TOKEN": ""}):
            for method, url in ROUTES:
                with self.subTest(url=url):
                    r = client.request(method, url, headers={"X-AI-Service-Token": ""})
                    self.assertEqual(r.status_code, 503)

    def test_right_token_passes(self):
        with patch.dict(os.environ, {"AI_SERVICE_TOKEN": "right"}):
            r = client.post("/generate-music", json=MUSIC, headers={"X-AI-Service-Token": "right"})
            self.assertEqual(r.status_code, 200)

    def test_health_is_open(self):
        self.assertEqual(client.get("/").status_code, 200)


if __name__ == "__main__":
    unittest.main()
