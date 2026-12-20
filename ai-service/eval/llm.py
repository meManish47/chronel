"""Groq chat calls for the eval: disk cache, rate-limit backoff, usage log.

The cache key covers model, messages and parameters, so a rerun with the
same inputs costs nothing and returns the same text.
"""
import hashlib
import json
import os
import re
import time
from pathlib import Path

CACHE_DIR = Path(__file__).parent / "cache"


class DailyLimitError(RuntimeError):
    """The provider's per-day quota is used up."""


class LLM:
    def __init__(self, client=None, cache_dir: Path = CACHE_DIR):
        if client is None:
            from dotenv import find_dotenv, load_dotenv
            from groq import Groq
            load_dotenv(find_dotenv())
            client = Groq(api_key=os.environ["GROQ_API_KEY"])
        self.client, self.cache_dir = client, cache_dir
        self.calls = self.cache_hits = self.tokens = 0

    def chat(self, model: str, messages: list[dict], **params) -> str:
        key = hashlib.sha256(json.dumps([model, messages, params], sort_keys=True).encode())
        path = self.cache_dir / f"{key.hexdigest()}.json"
        if path.exists():
            self.cache_hits += 1
            return json.loads(path.read_text())["text"]
        resp = self._with_backoff(lambda: self.client.chat.completions.create(
            model=model, messages=messages, **params))
        text = resp.choices[0].message.content or ""
        self.calls += 1
        self.tokens += getattr(resp.usage, "total_tokens", 0) or 0
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"model": model, "text": text}))
        return text

    @staticmethod
    def _with_backoff(call, attempts: int = 8):
        for i in range(attempts):
            try:
                return call()
            except Exception as e:
                msg = str(e)
                rate_limited = "429" in msg or "rate" in msg.lower()
                if not rate_limited or i == attempts - 1:
                    raise
                if "per day" in msg:  # daily quota: waiting minutes won't help
                    wait = re.search(r"try again in ([\w.]+)", msg, re.I)
                    raise DailyLimitError(
                        "daily request limit reached; rerun later to resume from the "
                        f"cache (Groq says retry in {wait.group(1) if wait else '?'})") from None
                # Groq says how long to wait, e.g. "Please try again in 7.5s"
                m = re.search(r"try again in ([\d.]+)(ms|s)", msg)
                wait = (float(m.group(1)) / (1000 if m.group(2) == "ms" else 1)) if m else 2 ** i
                time.sleep(min(wait + 1, 120))
