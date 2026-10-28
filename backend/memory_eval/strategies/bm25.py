"""BM25 over raw turns, with a small neighbor window."""

import time

from rank_bm25 import BM25Okapi

from ..strategies.common import ask_reader, format_turns, tokenize
from ..types import BuildStats, Turn

TOP_K = 8
NEIGHBOR_RADIUS = 2


class BM25Strategy:
    """Rank raw turns with BM25 and keep two turns on each side of each hit."""

    name = "bm25"

    def __init__(
        self,
        llm,
        reader_model: str,
        writer_model: str | None = None,
        top_k: int = TOP_K,
        neighbor_radius: int = NEIGHBOR_RADIUS,
    ):
        self.llm = llm
        self.reader_model = reader_model
        self.writer_model = writer_model
        self.top_k = top_k
        self.neighbor_radius = neighbor_radius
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

    def select(self, question: str, as_of_date: str) -> list[Turn]:
        """Return the top hits plus neighbors, still inside the date cutoff."""
        visible = self.visible_turns(as_of_date)
        if not visible:
            return []
        corpus = [tokenize(f"{turn.role} {turn.content}") for turn in visible]
        scores = BM25Okapi(corpus).get_scores(tokenize(question))
        ranked = sorted(
            range(len(visible)),
            key=lambda index: (-float(scores[index]), visible[index].turn_id),
        )[: self.top_k]
        by_id = {turn.turn_id: turn for turn in visible}
        chosen: set[int] = set()
        for index in ranked:
            center = visible[index].turn_id
            for offset in range(-self.neighbor_radius, self.neighbor_radius + 1):
                turn_id = center + offset
                if turn_id in by_id:
                    chosen.add(turn_id)
        return [by_id[turn_id] for turn_id in sorted(chosen)]

    def render_context(self, question: str, as_of_date: str) -> str:
        return format_turns(self.select(question, as_of_date))

    def answer(self, question: str, as_of_date: str):
        return ask_reader(
            self.llm,
            self.reader_model,
            self.render_context(question, as_of_date),
            question,
            as_of_date,
        )
