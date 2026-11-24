from groq import Groq
import os
import json
import logging
import resource
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dotenv import load_dotenv
from starlette.concurrency import run_in_threadpool

from config import settings
from db.pinecone_client import index
from utils.langfuse_client import langfuse

load_dotenv()

_api_key = os.getenv("GROQ_API_KEY", "")

if _api_key:
    client = Groq(api_key=_api_key)
else:
    client = None

RERANKER_MODELS = {
    "bge-base": "BAAI/bge-reranker-base",
    "minilm": "cross-encoder/ms-marco-MiniLM-L-6-v2",
}

_loaded_rerankers: dict = {}

# Child of uvicorn's logger so INFO lines show up in Render logs.
logger = logging.getLogger("uvicorn.error.rag")


def _peak_memory_mb() -> int:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(peak / (1024 ** 2 if sys.platform == "darwin" else 1024))


# ─── Reranker ─────────────────────────────────────────────────────────────────

def _get_reranker(model_key: str):
    model_name = RERANKER_MODELS[model_key]
    if model_name not in _loaded_rerankers:
        # If the process is OOM-killed, this is the last line in the log.
        logger.info("reranker=loading model=%s peak_mb=%d", model_name, _peak_memory_mb())
        from sentence_transformers import CrossEncoder
        _loaded_rerankers[model_name] = CrossEncoder(model_name)
        logger.info("reranker=loaded model=%s peak_mb=%d", model_name, _peak_memory_mb())
    return _loaded_rerankers[model_name]


def rerank_chunks(query: str, chunks: list, model_key: str, keep_top_k: int) -> tuple:
    reranker = _get_reranker(model_key)
    t0 = time.time()
    pairs = [[query, c] for c in chunks]
    scores = reranker.predict(pairs)
    ranked = sorted(zip(chunks, scores), key=lambda x: x[1], reverse=True)
    ms = round((time.time() - t0) * 1000, 2)
    return [c for c, _ in ranked[:keep_top_k]], ms


# ─── Query Decomposition ──────────────────────────────────────────────────────

def decompose_query(question: str) -> tuple[list[str], str, dict]:
    if not client:
        return [question], "lookup", {}

    try:
        response = client.chat.completions.create(
            model=settings.decompose_model,
            temperature=0,
            reasoning_effort="low",
            messages=[
                {"role": "system", "content": (
                    "Analyze the user's question and return ONLY a valid JSON object with two keys:\n"
                    "1. \"sub_questions\": an array of strings. If the question contains multiple distinct, "
                    "unrelated sub-questions, split them into separate array items. Otherwise return a single-item "
                    "array with the original question unchanged.\n"
                    "2. \"query_type\": either \"lookup\" (a direct factual retrieval, e.g. 'what is X') or "
                    "\"complex\" (requires comparison, interpretation, computation, or reasoning across facts).\n"
                    "Output ONLY valid JSON, no explanation, no markdown."
                )},
                {"role": "user", "content": question},
            ],
        )
        raw = response.choices[0].message.content.strip()
        parsed = json.loads(raw)
        sub_questions = parsed.get("sub_questions") or [question]
        query_type = parsed.get("query_type", "lookup")

        usage = {
            "prompt_tokens": response.usage.prompt_tokens,
            "completion_tokens": response.usage.completion_tokens,
            "total_tokens": response.usage.total_tokens,
        }
        print("-___---_--_-DECOMPOSED RQUERY TYPE -_-__-",query_type)
        return sub_questions, query_type, usage

    except Exception as e:
        print(f"[decompose_query] Error: {e} — fallback")
        return [question], "lookup", {}


# ─── Synchronous Pinecone search (runs in thread executor) ────────────────────

def _pinecone_search_sync(sub_question: str, note_id: int, fetch_k: int) -> list[str]:
    """Blocking Pinecone search call, safe to run inside run_in_threadpool."""
    results = index.search(
        namespace="__default__",
        query={
            "inputs": {"text": sub_question},
            "filter": {"note_id": {"$eq": note_id}},
            "top_k": fetch_k,
        },
    )
    chunks = []
    for hit in results.get("result", {}).get("hits", []):
        fields = hit.get("fields", {})
        text = fields.get("chunk_text") or fields.get("text", "")
        if text:
            chunks.append(text)
    return chunks


# ─── Main RAG Function ────────────────────────────────────────────────────────

async def query_note(note_id: int, question: str) -> dict:
    """
    1. Decompose the question into sub-questions (if multi-intent).
    2. For each sub-question: search Pinecone (non-blocking) + rerank.
    3. Merge and deduplicate chunks from all sub-queries.
    4. Build flat context and call Groq for final answer.
    """
    if not client:
        return {
            "answer": "GROQ_API_KEY is not configured.",
            "sources": [],
        }

    # ── Step 1: Query Decomposition ───────────────────────────────────
    sub_questions,query_type,decompose_usage = await run_in_threadpool(decompose_query, question)
    reasoning_effort = "low" if query_type == "lookup" else "high"
    print(f"[query_note] query_type={query_type} → reasoning_effort={reasoning_effort}")

    # ── Step 2: Retrieve + Rerank per sub-question ────────────────────
    fetch_k = settings.retrieval_top_k if settings.rerank_enabled else settings.rerank_top_k
    seen_texts: set[str] = set()
    merged_chunks: list[str] = []
    total_rerank_ms = 0.0
    reranked_count = 0
    fallback_count = 0

    retrieval_start = time.time()

    retrieval_obs = langfuse.start_observation(
        name="pinecone_search",
        as_type="retriever",
        input={
            "question": question,
            "sub_questions": sub_questions,
            "note_id": note_id,
        },
    )

    try:
        for sub_q in sub_questions:
            # Non-blocking: run sync Pinecone SDK call in thread pool
            try:
                raw_chunks = await run_in_threadpool(
                    _pinecone_search_sync, sub_q, note_id, fetch_k
                )
            except Exception as e:
                print(f"[query_note] Pinecone search error: {e}")
                continue

            # Rerank per sub-question
            if settings.rerank_enabled and raw_chunks:
                try:
                    reranked, rerank_ms = await run_in_threadpool(
                        rerank_chunks, sub_q, raw_chunks, settings.rerank_model, settings.rerank_top_k
                    )
                    total_rerank_ms += rerank_ms
                    reranked_count += 1
                except Exception as e:
                    fallback_count += 1
                    logger.warning("reranker=fallback error=%s: %s", type(e).__name__, e)
                    reranked = raw_chunks[:settings.rerank_top_k]
            else:
                reranked = raw_chunks[:settings.rerank_top_k]

            # Deduplicate by exact text match
            for chunk in reranked:
                if chunk not in seen_texts:
                    seen_texts.add(chunk)
                    merged_chunks.append(chunk)

        if not settings.rerank_enabled:
            rerank_status = "disabled"
        elif fallback_count:
            rerank_status = "fallback"
        elif reranked_count:
            rerank_status = "used"
        else:
            rerank_status = "no_chunks"
        logger.info("reranker=%s ms=%.0f peak_mb=%d", rerank_status, total_rerank_ms, _peak_memory_mb())

        retrieval_latency_ms = round((time.time() - retrieval_start) * 1000, 2)

        retrieval_obs.update(
            output={
                "chunks_found": len(merged_chunks),
                "sub_questions_count": len(sub_questions),
                "rerank_ms": total_rerank_ms,
            },
            metadata={
                "latency_ms": retrieval_latency_ms,
                "top_k": settings.rerank_top_k,
                "note_id": note_id,
                "reranking": rerank_status,
            },
        )
        retrieval_obs.end()

    except Exception as e:
        try:
            retrieval_obs.update(level="ERROR", status_message=str(e))
            retrieval_obs.end()
            langfuse.flush()
        except Exception:
            pass
        print(f"[query_note] Retrieval error: {e}")
        return {"answer": "Error searching documents.", "sources": []}

    if not merged_chunks:
        langfuse.flush()
        return {"answer": "No content found for this note.", "sources": []}

    # ── Step 3: Context Assembly ──────────────────────────────────────
    context = "\n\n---\n\n".join(merged_chunks)

    prompt = f"""You are a professional AI assistant.

Answer ONLY using the provided note content.

Rules:
1. Be concise and accurate.
2. Do not invent information.
3. Use bullet points when helpful.
4. Highlight important concepts using **bold** text.

Note Content:
{context}

Question:
{question}
"""

    # ── Step 4: Groq Generation ───────────────────────────────────────
    try:
        llm_start = time.time()

        generation_obs = langfuse.start_observation(
            name="groq_generation",
            as_type="generation",
            input={"question": question},
            model=settings.answer_model,
        )

        response = await run_in_threadpool(
            lambda: client.chat.completions.create(
                model=settings.answer_model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,
                reasoning_effort=reasoning_effort
            )
        )
        print("-___---___--USAGE---_--",response.usage)
        answer_text = response.choices[0].message.content

        llm_latency_ms = round((time.time() - llm_start) * 1000, 2)

        # ─── ADD THIS BLOCK HERE ───────────────────────────
        gen_usage = {
            "prompt_tokens": response.usage.prompt_tokens,
            "completion_tokens": response.usage.completion_tokens,
            "total_tokens": response.usage.total_tokens,
        }

        combined = {
            "decompose_prompt": decompose_usage.get("prompt_tokens", 0),
            "decompose_completion": decompose_usage.get("completion_tokens", 0),
            "generation_prompt": gen_usage["prompt_tokens"],
            "generation_completion": gen_usage["completion_tokens"],
            "total_tokens_full_query": decompose_usage.get("total_tokens", 0) + gen_usage["total_tokens"],
        }
        print(f"[query_note] FULL QUERY COST BREAKDOWN --- {combined}")
        # ─── END BLOCK ─────────────────────────────────────

        generation_obs.update(
            output={"answer": answer_text},
            metadata={
                "latency_ms": llm_latency_ms,
                "retrieved_chunks": len(merged_chunks),
                "sub_questions_count": len(sub_questions),
            },
        )
        generation_obs.end()
        langfuse.flush()

        return {
            "answer": answer_text,
            "sources": merged_chunks[:3],
        }

    except Exception as e:
        try:
            generation_obs.update(level="ERROR", status_message=str(e))
            generation_obs.end()
            langfuse.flush()
        except Exception:
            pass
        print(f"[query_note] Groq API error: {e}")
        return {"answer": "Error generating answer.", "sources": merged_chunks[:3]}