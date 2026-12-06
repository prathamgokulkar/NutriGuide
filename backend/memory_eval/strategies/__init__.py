"""Strategy registry. Heavy stores are constructed only for the chosen name."""

import os
from pathlib import Path

from ..encoding import SentenceTransformerEncoder
from ..strategies.agentic import AgenticSearchStrategy
from ..strategies.bm25 import BM25Strategy
from ..strategies.facts import FactsStrategy
from ..strategies.full_context import FullContextStrategy
from ..strategies.vector import VectorStrategy

STRATEGY_NAMES = (
    "full_context",
    "bm25",
    "vector",
    "facts_memory",
    "agentic_search",
)


def default_chroma_path() -> str:
    """Path for conversation embeddings, never the nutrition ``chroma_db``."""
    configured = os.getenv("MEMORY_CHROMA_PATH", "").strip()
    if configured:
        return configured
    return str(Path(__file__).resolve().parent.parent / "chroma_memory")


def create_strategy(
    name: str,
    *,
    llm,
    reader_model: str | None = None,
    writer_model: str | None = None,
    encoder=None,
    chroma_path: str | None = None,
    top_k: int | None = None,
):
    """Build one strategy. Reader and writer default to their env vars."""
    if name not in STRATEGY_NAMES:
        known = ", ".join(STRATEGY_NAMES)
        raise ValueError(f"Unknown memory strategy {name!r}. Expected one of: {known}")
    reader = reader_model or os.getenv("READER_MODEL", "").strip()
    writer = writer_model if writer_model is not None else os.getenv("WRITER_MODEL", "").strip()
    if not reader:
        raise ValueError("READER_MODEL is required")
    resolved_top_k = top_k if top_k is not None else int(os.getenv("MEMORY_TOP_K", "8"))
    path = chroma_path or default_chroma_path()
    if name == "full_context":
        return FullContextStrategy(llm, reader, writer or None)
    if name == "bm25":
        return BM25Strategy(llm, reader, writer or None, top_k=resolved_top_k)
    if name == "vector":
        return VectorStrategy(
            llm,
            reader,
            writer or None,
            encoder=encoder or SentenceTransformerEncoder(),
            chroma_path=path,
            top_k=resolved_top_k,
        )
    if name == "facts_memory":
        if not writer:
            raise ValueError("WRITER_MODEL is required for facts_memory")
        return FactsStrategy(
            llm,
            reader,
            writer,
            encoder=encoder or SentenceTransformerEncoder(),
            chroma_path=path,
            top_k=resolved_top_k,
        )
    return AgenticSearchStrategy(
        llm,
        reader,
        writer or None,
        encoder=encoder or SentenceTransformerEncoder(),
    )
