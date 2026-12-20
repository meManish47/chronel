"""Peak process memory of the reranker alone (no API). Prints raw JSON.

Run from ai-service/:
  python scripts/measure_reranker_memory.py [model] > measurements/<name>.json
"""
import json
import platform
import resource
import sys
import time
from datetime import datetime, timezone

MODEL = sys.argv[1] if len(sys.argv) > 1 else "BAAI/bge-reranker-base"
out = {"model": MODEL, "measured_at": datetime.now(timezone.utc).isoformat(),
       "platform": platform.platform(), "python": platform.python_version()}


def peak_mb():
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(peak / (1024 ** 2 if sys.platform == "darwin" else 1024))


out["peak_mb_start"] = peak_mb()
import sentence_transformers  # noqa: E402
import torch  # noqa: E402

out["versions"] = {"torch": torch.__version__, "sentence_transformers": sentence_transformers.__version__}
out["peak_mb_after_imports"] = peak_mb()
model = sentence_transformers.CrossEncoder(MODEL, device="cpu")
out["peak_mb_after_load"] = peak_mb()
pairs = [["what is retrieval augmented generation?", "word " * 90]] * 10
model.predict(pairs)  # warm-up
t0 = time.perf_counter()
model.predict(pairs)
out["rerank_10_chunks_ms"] = round((time.perf_counter() - t0) * 1000)
out["peak_mb_after_predict"] = peak_mb()
print(json.dumps(out, indent=2))
