import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import requests
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from services.pdf_service import download_pdf  # noqa: E402

URL = "https://bucket.example/f.pdf?X-Amz-Signature=SECRET"


class DownloadTest(unittest.TestCase):
    def failure(self, **kwargs):
        with patch("services.pdf_service.requests.get", **kwargs):
            with self.assertRaises(HTTPException) as ctx:
                download_pdf(URL)
        self.assertEqual(ctx.exception.status_code, 502)
        self.assertNotIn("SECRET", ctx.exception.detail)
        return ctx.exception.detail

    def test_http_error(self):
        resp = requests.Response()
        resp.status_code, resp.url = 403, URL
        self.assertIn("HTTP 403", self.failure(return_value=resp))

    def test_connection_error(self):
        detail = self.failure(side_effect=requests.ConnectionError(URL))
        self.assertIn("ConnectionError", detail)


if __name__ == "__main__":
    unittest.main()
