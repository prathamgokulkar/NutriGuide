"""Mem0-style fact extraction without a Mem0 dependency.

The writer model runs once per turn at build time. Facts keep their source
date so a later reader can prefer the latest update and can hide facts that
are newer than ``as_of_date``.
"""

import time
from dataclasses import dataclass

from ..encoding import Encoder, SentenceTransformerEncoder
from ..jsonutil import parse_json_object
from ..prompts import fact_messages
from ..strategies.common import ask_reader
from ..strategies.vector import COLLECTION_NAME as TURN_COLLECTION
from ..strategies.vector import assert_memory_store
from ..types import BuildStats, TokenUsage, Turn

FACT_COLLECTION = "conversation_facts"
TOP_K = 8


@dataclass(frozen=True)
class Fact:
    """One atomic fact extracted from a single turn."""

    fact_id: int
    text: str
    session_date: str
    source_turn_id: int


def parse_fact_texts(payload: str) -> list[str]:
    """Read ``{"facts": [...]}`` from writer output. Bad JSON yields no facts."""
    try:
        parsed = parse_json_object(payload)
    except (ValueError, TypeError):
        return []
    except Exception:
        return []
    raw_facts = parsed.get("facts", [])
    if not isinstance(raw_facts, list):
        return []
    texts: list[str] = []
    for item in raw_facts:
        if isinstance(item, str) and item.strip():
            texts.append(item.strip())
        elif isinstance(item, dict) and str(item.get("text", "")).strip():
            texts.append(str(item["text"]).strip())
    return texts


class FactsStrategy:
    """Extract facts with the writer, then embed them for the reader."""

    name = "facts_memory"

    def __init__(
        self,
        llm,
        reader_model: str,
        writer_model: str | None = None,
        *,
        encoder: Encoder | None = None,
        chroma_path: str,
        collection_name: str = FACT_COLLECTION,
        top_k: int = TOP_K,
    ):
        if not writer_model:
            raise ValueError("facts_memory requires a writer model")
        if collection_name == TURN_COLLECTION:
            raise ValueError("facts_memory must not reuse the turn collection")
        assert_memory_store(collection_name, chroma_path)
        self.llm = llm
        self.reader_model = reader_model
        self.writer_model = writer_model
        self.encoder = encoder or SentenceTransformerEncoder()
        self.chroma_path = chroma_path
        self.collection_name = collection_name
        self.top_k = top_k
        self.turns: list[Turn] = []
        self.facts: list[Fact] = []
        self._client = None

    def build(self, turns: list[Turn]) -> BuildStats:
        started = time.perf_counter()
        self.turns = sorted(turns, key=lambda turn: turn.turn_id)
        usage = TokenUsage()
        self.facts = []
        next_id = 1
        for turn in self.turns:
            completion = self.llm.complete(
                model=self.writer_model,
                messages=fact_messages(turn.session_date, turn.role, turn.content),
                tools=None,
            )
            usage.add(completion)
            for text in parse_fact_texts(completion.text):
                self.facts.append(
                    Fact(
                        fact_id=next_id,
                        text=text,
                        session_date=turn.session_date,
                        source_turn_id=turn.turn_id,
                    )
                )
                next_id += 1
        collection = self._reset_collection()
        if self.facts:
            documents = [
                f"{fact.session_date}: {fact.text}" for fact in self.facts
            ]
            collection.add(
                ids=[str(fact.fact_id) for fact in self.facts],
                documents=documents,
                embeddings=self.encoder.encode(documents),
                metadatas=[
                    {
                        "fact_id": fact.fact_id,
                        "session_date": fact.session_date,
                        "source_turn_id": fact.source_turn_id,
                    }
                    for fact in self.facts
                ],
            )
        stats = usage.build_stats(len(self.facts))
        stats.latency_ms = (time.perf_counter() - started) * 1000.0
        return stats

    def select(self, question: str, as_of_date: str) -> list[Fact]:
        """Nearest facts dated on or before ``as_of_date``."""
        by_id = {
            fact.fact_id: fact
            for fact in self.facts
            if fact.session_date <= as_of_date
        }
        if not by_id or self._client is None:
            return []
        collection = self._client.get_collection(self.collection_name)
        count = collection.count()
        if count <= 0:
            return []
        result = collection.query(
            query_embeddings=self.encoder.encode([question]),
            n_results=count,
        )
        id_rows = result.get("ids") or []
        if not id_rows:
            return []
        ranked: list[Fact] = []
        for raw_id in id_rows[0]:
            fact = by_id.get(int(raw_id))
            if fact is not None:
                ranked.append(fact)
            if len(ranked) >= self.top_k:
                break
        return ranked

    def render_context(self, question: str, as_of_date: str) -> str:
        lines = []
        for fact in self.select(question, as_of_date):
            lines.append(
                f"[fact {fact.fact_id} | {fact.session_date} | turn {fact.source_turn_id}] {fact.text}"
            )
        return "\n".join(lines)

    def answer(self, question: str, as_of_date: str):
        return ask_reader(
            self.llm,
            self.reader_model,
            self.render_context(question, as_of_date),
            question,
            as_of_date,
        )

    def close(self) -> None:
        client = self._client
        self._client = None
        if client is not None and hasattr(client, "close"):
            client.close()

    def _reset_collection(self):
        import chromadb

        self._client = chromadb.PersistentClient(path=self.chroma_path)
        names = set()
        for item in self._client.list_collections():
            names.add(item if isinstance(item, str) else item.name)
        if self.collection_name in names:
            self._client.delete_collection(self.collection_name)
        return self._client.get_or_create_collection(name=self.collection_name)
