"""Helpers shared by the five memory strategies."""

import re

from ..llm import Completion
from ..prompts import answer_messages
from ..types import TokenUsage, Turn


def format_turns(turns: list[Turn]) -> str:
    """Render turns in transcript order with ids and dates."""
    lines = [
        f"[{turn.turn_id} | {turn.session_date} | {turn.role}] {turn.content}"
        for turn in turns
    ]
    return "\n".join(lines)


def tokenize(text: str) -> list[str]:
    """Lowercase word tokens. Empty text becomes a single placeholder."""
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    return tokens or ["empty"]


def ask_reader(llm, reader_model: str, context: str, question: str, as_of_date: str):
    """Call the reader on one memory block and wrap the usage."""
    completion: Completion = llm.complete(
        model=reader_model,
        messages=answer_messages(context, question, as_of_date),
        tools=None,
    )
    usage = TokenUsage()
    usage.add(completion)
    answer = (completion.text or "").strip() or "not mentioned"
    return usage.answer_result(answer)


def preview(text: str, limit: int = 500) -> str:
    """Shorten a tool result for the call log."""
    if len(text) <= limit:
        return text
    return text[:limit] + "..."
