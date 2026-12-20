import asyncio
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
for name in ("dotenv", "db.pinecone_client", "utils.langfuse_client", "groq"):
    sys.modules.setdefault(name, MagicMock())
from services import rag_service  # noqa: E402

SECRET = "private note text"


class RerankerLogTest(unittest.TestCase):
    def run_query(self, **rerank):
        llm = MagicMock()
        llm.chat.completions.create.return_value.choices[0].message.content = "answer"
        with patch.object(rag_service, "client", llm), \
             patch.object(rag_service, "langfuse", MagicMock()), \
             patch.object(rag_service, "decompose_query", return_value=([SECRET], "lookup", {})), \
             patch.object(rag_service, "_pinecone_search_sync", return_value=[SECRET]), \
             patch.object(rag_service, "rerank_chunks", **rerank), \
             patch("builtins.print") as printed, \
             self.assertLogs("uvicorn.error.rag") as logs:
            llm.chat.completions.create.return_value.usage.total_tokens = 1
            result = asyncio.run(rag_service.query_note(1, SECRET))
        output = " ".join(logs.output) + str(printed.call_args_list)
        self.assertNotIn(SECRET, output)
        self.assertEqual(result["answer"], "answer")
        return output

    def test_used(self):
        self.assertIn("reranker=used", self.run_query(return_value=([SECRET], 5.0)))

    def test_fallback_is_visible(self):
        out = self.run_query(side_effect=RuntimeError("boom"))
        self.assertIn("reranker=fallback error=RuntimeError: boom", out)


if __name__ == "__main__":
    unittest.main()
