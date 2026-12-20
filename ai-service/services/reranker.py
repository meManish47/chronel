"""Cross-encoder reranker, shared by the API and the eval harness."""
import logging
import resource
import sys
import time

RERANKER_MODELS = {
    "bge-base": "BAAI/bge-reranker-base",
    "minilm": "cross-encoder/ms-marco-MiniLM-L-6-v2",
}

_loaded_rerankers: dict = {}

# Child of uvicorn's logger so INFO lines show up in Render logs.
logger = logging.getLogger("uvicorn.error.rag")


def peak_memory_mb() -> int:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(peak / (1024 ** 2 if sys.platform == "darwin" else 1024))


# ─── Reranker ─────────────────────────────────────────────────────────────────

def _get_reranker(model_key: str):
    model_name = RERANKER_MODELS[model_key]
    if model_name not in _loaded_rerankers:
        # If the process is OOM-killed, this is the last line in the log.
        logger.info("reranker=loading model=%s peak_mb=%d", model_name, peak_memory_mb())
        from sentence_transformers import CrossEncoder
        _loaded_rerankers[model_name] = CrossEncoder(model_name)
        logger.info("reranker=loaded model=%s peak_mb=%d", model_name, peak_memory_mb())
    return _loaded_rerankers[model_name]


def rerank_chunks(query: str, chunks: list, model_key: str, keep_top_k: int) -> tuple:
    reranker = _get_reranker(model_key)
    t0 = time.time()
    pairs = [[query, c] for c in chunks]
    scores = reranker.predict(pairs)
    ranked = sorted(zip(chunks, scores), key=lambda x: x[1], reverse=True)
    ms = round((time.time() - t0) * 1000, 2)
    return [c for c, _ in ranked[:keep_top_k]], ms
