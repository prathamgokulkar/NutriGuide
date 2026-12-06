"""Adapt chat rows to a memory strategy without changing the default chat path.

``MEMORY_STRATEGY`` is read by the chat endpoint. This module is imported
only when that variable is set, so an unset flag does not open a second
Chroma store or require writer credentials.
"""

import os
from datetime import date, datetime
from pathlib import Path

from .strategies import create_strategy
from .types import Turn


class LazyEvalClient:
    """Construct the networked eval client on the first completion.

    Retrieval strategies can build a context block without an API key.
    Fact extraction and agentic search still fail clearly when the key or
    model id is missing, because that is when they call ``complete``.
    """

    def __init__(self, cache_dir: Path | None = None):
        self._cache_dir = cache_dir
        self._inner = None

    def complete(self, **kwargs):
        if self._inner is None:
            from .llm import eval_client_from_env

            cache_dir = self._cache_dir or Path(__file__).resolve().parent / ".cache"
            self._inner = eval_client_from_env(cache_dir=cache_dir)
        return self._inner.complete(**kwargs)


def _session_date(timestamp) -> str:
    if timestamp is None:
        return date.today().isoformat()
    if isinstance(timestamp, datetime):
        return timestamp.date().isoformat()
    if hasattr(timestamp, "isoformat"):
        return timestamp.isoformat()
    return date.today().isoformat()


def turns_from_chat_rows(rows) -> list[Turn]:
    """Map stored chat rows onto benchmark turns. ``bot`` becomes ``assistant``."""
    turns: list[Turn] = []
    for index, row in enumerate(rows, start=1):
        sender = getattr(row, "sender", "") or ""
        role = "user" if sender == "user" else "assistant"
        turns.append(
            Turn(
                turn_id=index,
                session_date=_session_date(getattr(row, "timestamp", None)),
                role=role,
                content=getattr(row, "message", "") or "",
            )
        )
    return turns


def render_history_override(
    strategy_name: str,
    rows,
    question: str,
    as_of_date: str,
    *,
    llm=None,
    reader_model: str | None = None,
    writer_model: str | None = None,
    encoder=None,
    chroma_path: str | None = None,
) -> str:
    """Build memory for this session and return the text that replaces the history block.

    Recipe retrieval stays in the chat endpoint. This function does not
    answer the user.
    """
    if not strategy_name.strip():
        raise ValueError("MEMORY_STRATEGY is empty")
    client = llm if llm is not None else LazyEvalClient()
    reader = reader_model if reader_model is not None else os.getenv("READER_MODEL", "").strip()
    writer = writer_model if writer_model is not None else os.getenv("WRITER_MODEL", "").strip()
    strategy = create_strategy(
        strategy_name.strip(),
        llm=client,
        reader_model=reader,
        writer_model=writer,
        encoder=encoder,
        chroma_path=chroma_path,
    )
    try:
        strategy.build(turns_from_chat_rows(rows))
        return strategy.render_context(question, as_of_date)
    finally:
        close = getattr(strategy, "close", None)
        if close is not None:
            close()
