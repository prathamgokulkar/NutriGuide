"""Embed raw turns into a conversation Chroma collection.

The collection name and path are separate from the nutrition index. This
module refuses the ``recipes`` collection and a path named ``chroma_db``.
"""

import time
from pathlib import Path

from ..encoding import Encoder, SentenceTransformerEncoder
from ..strategies.common import ask_reader, format_turns
from ..types import BuildStats, Turn

COLLECTION_NAME = "conversation_turns"
TOP_K = 8


def assert_memory_store(collection_name: str, chroma_path: str) -> None:
    """Stop before a strategy can open the nutrition vector store."""
    if collection_name == "recipes":
        raise RuntimeError(
            "memory eval refuses the nutrition collection name 'recipes'"
        )
    path = Path(chroma_path)
    if path.name == "chroma_db":
        raise RuntimeError("memory eval refuses the nutrition Chroma path chroma_db")


class VectorStrategy:
    """Embed each raw turn and retrieve the nearest dated turns."""

    name = "vector"

    def __init__(
        self,
        llm,
        reader_model: str,
        writer_model: str | None = None,
        *,
        encoder: Encoder | None = None,
        chroma_path: str,
        collection_name: str = COLLECTION_NAME,
        top_k: int = TOP_K,
    ):
        assert_memory_store(collection_name, chroma_path)
        self.llm = llm
        self.reader_model = reader_model
        self.writer_model = writer_model
        self.encoder = encoder or SentenceTransformerEncoder()
        self.chroma_path = chroma_path
        self.collection_name = collection_name
        self.top_k = top_k
        self.turns: list[Turn] = []
        self._client = None

    def build(self, turns: list[Turn]) -> BuildStats:
        started = time.perf_counter()
        self.turns = sorted(turns, key=lambda turn: turn.turn_id)
        collection = self._reset_collection()
        if self.turns:
            documents = [f"{turn.session_date} {turn.role}: {turn.content}" for turn in self.turns]
            embeddings = self.encoder.encode(documents)
            collection.add(
                ids=[str(turn.turn_id) for turn in self.turns],
                documents=documents,
                embeddings=embeddings,
                metadatas=[
                    {
                        "turn_id": turn.turn_id,
                        "session_date": turn.session_date,
                        "role": turn.role,
                    }
                    for turn in self.turns
                ],
            )
        return BuildStats(
            latency_ms=(time.perf_counter() - started) * 1000.0,
            n_items_stored=len(self.turns),
        )

    def select(self, question: str, as_of_date: str) -> list[Turn]:
        """Nearest turns at or before ``as_of_date``, in rank order then id order."""
        by_id = {
            turn.turn_id: turn
            for turn in self.turns
            if turn.session_date <= as_of_date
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
        ranked: list[Turn] = []
        for raw_id in id_rows[0]:
            turn = by_id.get(int(raw_id))
            if turn is not None:
                ranked.append(turn)
            if len(ranked) >= self.top_k:
                break
        return ranked

    def render_context(self, question: str, as_of_date: str) -> str:
        selected = self.select(question, as_of_date)
        ordered = sorted(selected, key=lambda turn: turn.turn_id)
        return format_turns(ordered)

    def answer(self, question: str, as_of_date: str):
        return ask_reader(
            self.llm,
            self.reader_model,
            self.render_context(question, as_of_date),
            question,
            as_of_date,
        )

    def close(self) -> None:
        """Release the local Chroma client so temporary directories can be removed."""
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
