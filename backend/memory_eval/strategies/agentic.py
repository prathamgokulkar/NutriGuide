"""Reader searches the raw history with tools, capped at 15 model steps."""

import json
import re
import time

from rank_bm25 import BM25Okapi

from ..encoding import Encoder, SentenceTransformerEncoder
from ..prompts import AGENT_SYSTEM, FORCE_ANSWER
from ..strategies.common import format_turns, preview, tokenize
from ..types import BuildStats, TokenUsage, ToolCallLog, Turn

MAX_STEPS = 15
TOOL_RESULT_CHARS = 4000
BM25_HITS = 8
SEMANTIC_HITS = 8
GREP_HITS = 20
READ_SPAN = 20

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "grep_history",
            "description": "Return up to 20 turns whose text matches a regular expression.",
            "parameters": {
                "type": "object",
                "properties": {"regex": {"type": "string"}},
                "required": ["regex"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "bm25_search",
            "description": "Return the top 8 turns by BM25 score for a query.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "semantic_search",
            "description": "Return the top 8 turns by embedding similarity to a query.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_turns",
            "description": "Read an inclusive turn-id range. The window is capped at 20 turns.",
            "parameters": {
                "type": "object",
                "properties": {
                    "start": {"type": "integer"},
                    "end": {"type": "integer"},
                },
                "required": ["start", "end"],
            },
        },
    },
]


def _cosine(left: list[float], right: list[float]) -> float:
    dot = 0.0
    left_norm = 0.0
    right_norm = 0.0
    for left_value, right_value in zip(left, right):
        dot += left_value * right_value
        left_norm += left_value * left_value
        right_norm += right_value * right_value
    if left_norm <= 0.0 or right_norm <= 0.0:
        return 0.0
    return dot / ((left_norm ** 0.5) * (right_norm ** 0.5))


class AgenticSearchStrategy:
    """Let the reader grep, rank, and read the raw transcript."""

    name = "agentic_search"

    def __init__(
        self,
        llm,
        reader_model: str,
        writer_model: str | None = None,
        *,
        encoder: Encoder | None = None,
        max_steps: int = MAX_STEPS,
    ):
        self.llm = llm
        self.reader_model = reader_model
        self.writer_model = writer_model
        self.encoder = encoder or SentenceTransformerEncoder()
        self.max_steps = max_steps
        self.turns: list[Turn] = []
        self.embeddings: list[list[float]] = []

    def build(self, turns: list[Turn]) -> BuildStats:
        """Embed turns for semantic_search. This build does not call a writer."""
        started = time.perf_counter()
        self.turns = sorted(turns, key=lambda turn: turn.turn_id)
        if self.turns:
            self.embeddings = self.encoder.encode([turn.content for turn in self.turns])
        else:
            self.embeddings = []
        return BuildStats(
            latency_ms=(time.perf_counter() - started) * 1000.0,
            n_items_stored=len(self.turns),
        )

    def visible_turns(self, as_of_date: str) -> list[Turn]:
        return [turn for turn in self.turns if turn.session_date <= as_of_date]

    def answer(self, question: str, as_of_date: str):
        text, _evidence, usage, logs = self._run(question, as_of_date)
        return usage.answer_result(text, logs)

    def render_context(self, question: str, as_of_date: str) -> str:
        """Return tool evidence. If the model called no tools, return the dated transcript."""
        _text, evidence, _usage, _logs = self._run(question, as_of_date)
        if evidence:
            return "\n\n".join(evidence)
        return format_turns(self.visible_turns(as_of_date))

    def _run(self, question: str, as_of_date: str):
        visible = self.visible_turns(as_of_date)
        messages: list[dict] = [
            {"role": "system", "content": AGENT_SYSTEM.format(as_of_date=as_of_date)},
            {
                "role": "user",
                "content": f"As of: {as_of_date}\n\nQUESTION:\n{question}",
            },
        ]
        usage = TokenUsage()
        logs: list[ToolCallLog] = []
        evidence: list[str] = []
        final_text = ""
        for step in range(1, self.max_steps + 1):
            allow_tools = step < self.max_steps
            if not allow_tools:
                messages.append({"role": "user", "content": FORCE_ANSWER})
            completion = self.llm.complete(
                model=self.reader_model,
                messages=messages,
                tools=TOOLS if allow_tools else None,
            )
            usage.add(completion)
            if allow_tools and completion.tool_calls:
                messages.append(_assistant_message(completion))
                for call in completion.tool_calls:
                    result = self._dispatch(call.name, call.arguments, visible)
                    evidence.append(result)
                    logs.append(
                        ToolCallLog(
                            step=step,
                            name=call.name,
                            arguments=dict(call.arguments),
                            result_preview=preview(result),
                        )
                    )
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call.id,
                            "content": result[:TOOL_RESULT_CHARS],
                        }
                    )
                continue
            final_text = (completion.text or "").strip()
            break
        return final_text or "not mentioned", evidence, usage, logs

    def _dispatch(self, name: str, arguments: dict, visible: list[Turn]) -> str:
        try:
            if name == "grep_history":
                return _grep(str(arguments.get("regex", "")), visible)
            if name == "bm25_search":
                return _bm25(str(arguments.get("query", "")), visible)
            if name == "semantic_search":
                return self._semantic(str(arguments.get("query", "")), visible)
            if name == "read_turns":
                return _read(arguments.get("start"), arguments.get("end"), visible)
        except Exception as exc:
            return f"tool error: {exc}"
        return f"unknown tool: {name}"

    def _semantic(self, query: str, visible: list[Turn]) -> str:
        if not query.strip() or not visible:
            return "no matches"
        by_id = {turn.turn_id: index for index, turn in enumerate(self.turns)}
        query_vector = self.encoder.encode([query])[0]
        scored: list[tuple[float, Turn]] = []
        for turn in visible:
            index = by_id.get(turn.turn_id)
            if index is None or index >= len(self.embeddings):
                continue
            scored.append((_cosine(query_vector, self.embeddings[index]), turn))
        scored.sort(key=lambda item: (-item[0], item[1].turn_id))
        chosen = [turn for _score, turn in scored[:SEMANTIC_HITS]]
        return format_turns(chosen) or "no matches"


def _assistant_message(completion) -> dict:
    tool_calls = []
    for call in completion.tool_calls:
        tool_calls.append(
            {
                "id": call.id,
                "type": "function",
                "function": {
                    "name": call.name,
                    "arguments": json.dumps(call.arguments),
                },
            }
        )
    return {
        "role": "assistant",
        "content": completion.text or "",
        "tool_calls": tool_calls,
    }


def _grep(pattern: str, turns: list[Turn]) -> str:
    if not pattern:
        return "missing regex"
    try:
        compiled = re.compile(pattern, re.IGNORECASE)
    except re.error as exc:
        return f"invalid regex: {exc}"
    hits = [turn for turn in turns if compiled.search(turn.content)]
    return format_turns(hits[:GREP_HITS]) or "no matches"


def _bm25(query: str, turns: list[Turn]) -> str:
    if not query.strip() or not turns:
        return "no matches"
    corpus = [tokenize(turn.content) for turn in turns]
    scores = BM25Okapi(corpus).get_scores(tokenize(query))
    ranked = sorted(
        range(len(turns)),
        key=lambda index: (-float(scores[index]), turns[index].turn_id),
    )[:BM25_HITS]
    return format_turns([turns[index] for index in ranked]) or "no matches"


def _read(start, end, turns: list[Turn]) -> str:
    try:
        start_id = int(start)
        end_id = int(end)
    except (TypeError, ValueError):
        return "start and end must be integers"
    if end_id < start_id:
        start_id, end_id = end_id, start_id
    if end_id - start_id + 1 > READ_SPAN:
        end_id = start_id + READ_SPAN - 1
    selected = [turn for turn in turns if start_id <= turn.turn_id <= end_id]
    return format_turns(selected) or "no turns in range"
