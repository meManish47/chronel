"""All RAG settings in one place. Every value can be overridden by an env var."""
import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


def _int(name: str, default: int, minimum: int = 1) -> int:
    value = int(os.getenv(name) or default)
    if value < minimum:
        raise ValueError(f"{name} must be >= {minimum}, got {value}")
    return value


def _bool(name: str, default: bool) -> bool:
    raw = (os.getenv(name) or str(default)).strip().lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"{name} must be true or false, got {raw!r}")


@dataclass(frozen=True)
class Settings:
    chunk_size: int  # characters
    chunk_overlap: int  # characters
    preserve_paragraphs: bool  # False = old behavior: collapse all whitespace
    retrieval_top_k: int  # chunks fetched from Pinecone when reranking
    rerank_top_k: int  # chunks kept per sub-question
    rerank_enabled: bool
    rerank_model: str  # key into RERANKER_MODELS
    answer_model: str
    decompose_model: str
    task_model: str


def load_settings() -> Settings:
    s = Settings(
        chunk_size=_int("CHUNK_SIZE", 400),
        chunk_overlap=_int("CHUNK_OVERLAP", 100, minimum=0),
        preserve_paragraphs=_bool("CHUNK_PRESERVE_PARAGRAPHS", True),
        retrieval_top_k=_int("RETRIEVAL_TOP_K", 10),
        rerank_top_k=_int("RERANK_TOP_K", 5),
        rerank_enabled=_bool("RERANK_ENABLED", True),
        rerank_model=os.getenv("RERANK_MODEL") or "bge-base",
        answer_model=os.getenv("ANSWER_MODEL") or "openai/gpt-oss-120b",
        decompose_model=os.getenv("DECOMPOSE_MODEL") or "openai/gpt-oss-120b",
        task_model=os.getenv("TASK_MODEL") or "gemini-2.5-flash",
    )
    if s.rerank_top_k > s.retrieval_top_k:
        raise ValueError("RERANK_TOP_K cannot be larger than RETRIEVAL_TOP_K")
    return s


settings = load_settings()
