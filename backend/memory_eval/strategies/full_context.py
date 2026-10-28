"""Send the dated raw transcript to the reader."""

import time

from ..strategies.common import ask_reader, format_turns
from ..types import BuildStats, Turn


class FullContextStrategy:
    """Reader sees every turn on or before the question date. Build is free."""

    name = "full_context"

    def __init__(self, llm, reader_model: str, writer_model: str | None = None):
        self.llm = llm
        self.reader_model = reader_model
        self.writer_model = writer_model
        self.turns: list[Turn] = []

    def build(self, turns: list[Turn]) -> BuildStats:
        started = time.perf_counter()
        self.turns = sorted(turns, key=lambda turn: turn.turn_id)
        return BuildStats(
            latency_ms=(time.perf_counter() - started) * 1000.0,
            n_items_stored=len(self.turns),
        )

    def visible_turns(self, as_of_date: str) -> list[Turn]:
        return [turn for turn in self.turns if turn.session_date <= as_of_date]

    def render_context(self, question: str, as_of_date: str) -> str:
        del question
        return format_turns(self.visible_turns(as_of_date))

    def answer(self, question: str, as_of_date: str):
        return ask_reader(
            self.llm,
            self.reader_model,
            self.render_context(question, as_of_date),
            question,
            as_of_date,
        )
