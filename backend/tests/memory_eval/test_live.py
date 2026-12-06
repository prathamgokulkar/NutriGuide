"""Live-chat adapter tests. They do not import the recipe RAG pipeline."""

from datetime import datetime, timezone

from memory_eval.live import render_history_override, turns_from_chat_rows
from memory_eval.types import Turn

from .fakes import ScriptedLLM


class _Row:
    def __init__(self, sender: str, message: str, timestamp):
        self.sender = sender
        self.message = message
        self.timestamp = timestamp


def test_chat_rows_map_bot_to_assistant_and_keep_dates():
    rows = [
        _Row("user", "hello", datetime(2026, 1, 6, 12, 0, tzinfo=timezone.utc)),
        _Row("bot", "hi", datetime(2026, 1, 6, 12, 1, tzinfo=timezone.utc)),
    ]
    turns = turns_from_chat_rows(rows)
    assert turns == [
        Turn(1, "2026-01-06", "user", "hello"),
        Turn(2, "2026-01-06", "assistant", "hi"),
    ]


def test_history_override_hides_turns_after_the_as_of_date():
    rows = [
        _Row("user", "allergic to peanuts", datetime(2026, 1, 6, tzinfo=timezone.utc)),
        _Row("bot", "Noted", datetime(2026, 1, 6, tzinfo=timezone.utc)),
        _Row("user", "FUTURE_SNACK", datetime(2026, 3, 1, tzinfo=timezone.utc)),
    ]
    text = render_history_override(
        "full_context",
        rows,
        "What should I snack on?",
        "2026-02-01",
        llm=ScriptedLLM([]),
        reader_model="reader-model",
        writer_model="",
    )
    assert "allergic to peanuts" in text
    assert "Noted" in text
    assert "FUTURE_SNACK" not in text


def test_unknown_strategy_is_rejected():
    try:
        render_history_override(
            "summary",
            [],
            "hello",
            "2026-03-01",
            llm=ScriptedLLM([]),
            reader_model="reader-model",
        )
        raise AssertionError("unknown strategy should fail")
    except ValueError as exc:
        assert "summary" in str(exc)
