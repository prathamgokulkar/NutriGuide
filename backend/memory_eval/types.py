"""Shared records for conversation-memory strategies."""

from dataclasses import dataclass, field
from typing import Literal, Protocol, runtime_checkable

Role = Literal["user", "assistant"]


@dataclass(frozen=True)
class Turn:
    """One message in a dated NutriGuide conversation."""

    turn_id: int
    session_date: str
    role: Role
    content: str


@dataclass(frozen=True)
class ToolCallLog:
    """One tool invocation made while answering a question."""

    step: int
    name: str
    arguments: dict
    result_preview: str


@dataclass
class TokenUsage:
    """Token and timing totals for a build or an answer."""

    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    n_llm_calls: int = 0
    latency_ms: float = 0.0

    def add(self, completion: object) -> None:
        """Add one logical LLM call, including a disk-cache replay."""
        self.input_tokens += int(getattr(completion, "input_tokens"))
        self.output_tokens += int(getattr(completion, "output_tokens"))
        self.cached_tokens += int(getattr(completion, "cached_tokens"))
        self.n_llm_calls += 1
        self.latency_ms += float(getattr(completion, "latency_ms"))

    def build_stats(self, n_items_stored: int) -> "BuildStats":
        return BuildStats(
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
            cached_tokens=self.cached_tokens,
            n_llm_calls=self.n_llm_calls,
            latency_ms=self.latency_ms,
            n_items_stored=n_items_stored,
        )

    def answer_result(
        self,
        answer: str,
        tool_calls: list[ToolCallLog] | None = None,
    ) -> "AnswerResult":
        return AnswerResult(
            answer=answer,
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
            cached_tokens=self.cached_tokens,
            n_llm_calls=self.n_llm_calls,
            latency_ms=self.latency_ms,
            tool_calls=list(tool_calls or []),
        )


@dataclass
class BuildStats:
    """Cost of preparing memory before any question is asked."""

    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    n_llm_calls: int = 0
    latency_ms: float = 0.0
    n_items_stored: int = 0


@dataclass
class AnswerResult:
    """Cost and text of one memory-backed answer."""

    answer: str
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    n_llm_calls: int = 0
    latency_ms: float = 0.0
    tool_calls: list[ToolCallLog] = field(default_factory=list)


@runtime_checkable
class MemoryStrategy(Protocol):
    """Build memory once, then answer questions as of a given date.

    ``render_context`` returns the memory text ``answer`` would show the
    reader. The live chat path can insert that text without replacing
    recipe retrieval.
    """

    name: str

    def build(self, turns: list[Turn]) -> BuildStats:
        """Index ``turns``. Only ``facts_memory`` should call a writer model."""

    def answer(self, question: str, as_of_date: str) -> AnswerResult:
        """Answer using turns whose ``session_date`` is on or before ``as_of_date``."""

    def render_context(self, question: str, as_of_date: str) -> str:
        """Return the dated memory block for this question."""
