"""Lazy sentence-transformer encoder for conversation memory.

The nutrition index is not opened here. Callers pass a fake encoder in tests
so importing a strategy does not download a model.
"""

import os
from typing import Protocol


class Encoder(Protocol):
    """Encode a batch of strings into vectors."""

    def encode(self, texts: list[str]) -> list[list[float]]:
        """Return one vector per input string, in the same order."""


class SentenceTransformerEncoder:
    """Encode with the same model name the recipe index uses, on CPU."""

    def __init__(self, model_name: str | None = None):
        self.model_name = model_name or os.getenv("EMBEDDING_MODEL_NAME", "all-MiniLM-L6-v2")
        self._model = None

    def encode(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_name, device="cpu")
        vectors = self._model.encode(list(texts), show_progress_bar=False)
        return [vector.tolist() for vector in vectors]
