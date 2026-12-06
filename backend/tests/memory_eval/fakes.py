"""Scripted models for strategy tests. No network calls."""

from memory_eval.llm import Completion, ToolCallRequest


class ScriptedLLM:
    """Return queued completions and record every call."""

    def __init__(self, completions: list[Completion]):
        self._queue = list(completions)
        self.calls: list[dict] = []

    def complete(
        self,
        *,
        model: str,
        messages: list[dict],
        tools: list[dict] | None = None,
        seed: int | None = None,
    ) -> Completion:
        self.calls.append({"model": model, "messages": messages, "tools": tools, "seed": seed})
        if not self._queue:
            raise AssertionError("ScriptedLLM ran out of completions")
        return self._queue.pop(0)


def text_completion(text: str, *, input_tokens: int = 11, output_tokens: int = 7) -> Completion:
    return Completion(
        text=text,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cached_tokens=0,
        latency_ms=4.0,
    )


def tool_completion(name: str, arguments: dict, call_id: str = "call-1") -> Completion:
    return Completion(
        text="",
        tool_calls=[ToolCallRequest(id=call_id, name=name, arguments=arguments)],
        input_tokens=5,
        output_tokens=3,
        cached_tokens=0,
        latency_ms=2.0,
    )


class KeywordEncoder:
    """Two-axis encoder: peanut vs calorie. Other text is a third axis."""

    def encode(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for text in texts:
            lowered = text.lower()
            vectors.append(
                [
                    1.0 if "peanut" in lowered else 0.0,
                    1.0 if "1800" in lowered or "calorie" in lowered else 0.0,
                    0.0 if ("peanut" in lowered or "1800" in lowered or "calorie" in lowered) else 1.0,
                ]
            )
        return vectors
