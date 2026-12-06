"""Strategy tests with a scripted LLM and a temporary Chroma directory."""

from memory_eval.strategies.agentic import AgenticSearchStrategy
from memory_eval.strategies.bm25 import BM25Strategy
from memory_eval.strategies.facts import FactsStrategy
from memory_eval.strategies import create_strategy
from memory_eval.strategies.full_context import FullContextStrategy
from memory_eval.strategies.vector import VectorStrategy
from memory_eval.types import Turn

from .fakes import KeywordEncoder, ScriptedLLM, text_completion, tool_completion


def _turn(turn_id: int, day: str, content: str, role: str = "user") -> Turn:
    return Turn(turn_id=turn_id, session_date=day, role=role, content=content)


def _reader_text(llm: ScriptedLLM) -> str:
    message = llm.calls[-1]["messages"][-1]["content"]
    return message


def test_full_context_hides_turns_after_the_question_date():
    llm = ScriptedLLM([text_completion("1800 calories")])
    strategy = FullContextStrategy(llm, reader_model="reader-model", writer_model="writer-model")
    stats = strategy.build(
        [
            _turn(1, "2026-01-06", "calorie goal is 1800"),
            _turn(2, "2026-03-01", "FUTURE_GOAL 2100"),
        ]
    )

    assert stats.n_llm_calls == 0
    result = strategy.answer("What is the calorie goal?", "2026-02-01")

    assert result.answer == "1800 calories"
    assert result.n_llm_calls == 1
    assert llm.calls[0]["model"] == "reader-model"
    prompt = _reader_text(llm)
    assert "calorie goal is 1800" in prompt
    assert "FUTURE_GOAL" not in prompt


def test_bm25_keeps_two_neighbors_and_drops_future_hits():
    llm = ScriptedLLM([text_completion("allergic to peanuts")])
    strategy = BM25Strategy(llm, reader_model="reader-model", top_k=1, neighbor_radius=2)
    strategy.build(
        [
            _turn(1, "2026-01-01", "far-turn rice and beans"),
            _turn(8, "2026-01-01", "left-two marker"),
            _turn(9, "2026-01-01", "left-one marker"),
            _turn(10, "2026-01-06", "allergic to peanuts"),
            _turn(11, "2026-01-06", "right-one marker"),
            _turn(12, "2026-01-06", "right-two marker"),
            _turn(13, "2026-01-06", "outside-window marker"),
            _turn(30, "2026-03-01", "future-peanut allergic to peanuts"),
        ]
    )

    context = strategy.render_context("peanuts", "2026-02-01")

    assert "allergic to peanuts" in context
    assert "left-two marker" in context
    assert "right-two marker" in context
    assert "outside-window marker" not in context
    assert "far-turn" not in context
    assert "future-peanut" not in context
    strategy.answer("peanuts", "2026-02-01")
    assert llm.calls[0]["model"] == "reader-model"


def test_vector_uses_a_separate_collection_and_date_cutoff(tmp_path):
    llm = ScriptedLLM([text_completion("allergic to peanuts")])
    strategy = VectorStrategy(
        llm,
        "reader-model",
        encoder=KeywordEncoder(),
        chroma_path=str(tmp_path / "memory"),
        top_k=1,
    )
    try:
        strategy.build(
            [
                _turn(1, "2026-01-06", "allergic to peanuts"),
                _turn(2, "2026-01-06", "ate rice and beans"),
                _turn(3, "2026-03-01", "future allergic to peanuts"),
            ]
        )
        names = {
            item if isinstance(item, str) else item.name
            for item in strategy._client.list_collections()
        }
        assert names == {"conversation_turns"}
        context = strategy.render_context("peanut snack", "2026-02-01")
        assert "allergic to peanuts" in context
        assert "future allergic" not in context
        assert "rice and beans" not in context
    finally:
        strategy.close()


def test_vector_refuses_the_nutrition_store(tmp_path):
    llm = ScriptedLLM([])
    try:
        VectorStrategy(llm, "reader-model", chroma_path=str(tmp_path / "chroma_db"))
        raise AssertionError("chroma_db path should be refused")
    except RuntimeError as exc:
        assert "chroma_db" in str(exc)
    try:
        VectorStrategy(
            llm,
            "reader-model",
            chroma_path=str(tmp_path / "memory"),
            collection_name="recipes",
        )
        raise AssertionError("recipes collection should be refused")
    except RuntimeError as exc:
        assert "recipes" in str(exc)


def test_facts_memory_uses_the_writer_at_build_and_the_reader_at_answer(tmp_path):
    llm = ScriptedLLM(
        [
            text_completion('{"facts": ["calorie goal is 1800"]}'),
            text_completion('{"facts": ["calorie goal is 2100"]}'),
            text_completion("1800"),
        ]
    )
    strategy = FactsStrategy(
        llm,
        reader_model="reader-model",
        writer_model="writer-model",
        encoder=KeywordEncoder(),
        chroma_path=str(tmp_path / "facts"),
    )
    try:
        stats = strategy.build(
            [
                _turn(1, "2026-01-06", "I would like a lower intake"),
                _turn(2, "2026-02-17", "FUTURE_FACT goal is now 2100"),
            ]
        )
        assert stats.n_llm_calls == 2
        assert stats.n_items_stored == 2
        assert [call["model"] for call in llm.calls] == ["writer-model", "writer-model"]
        context = strategy.render_context("What is the calorie goal?", "2026-02-01")
        assert "calorie goal is 1800" in context
        assert "2100" not in context
        result = strategy.answer("What is the calorie goal?", "2026-02-01")
        assert result.answer == "1800"
        assert llm.calls[-1]["model"] == "reader-model"
    finally:
        strategy.close()


def test_facts_memory_keeps_a_bad_writer_payload_from_stopping_the_build(tmp_path):
    llm = ScriptedLLM([text_completion("not json")])
    strategy = FactsStrategy(
        llm,
        reader_model="reader-model",
        writer_model="writer-model",
        encoder=KeywordEncoder(),
        chroma_path=str(tmp_path / "facts-bad"),
    )
    try:
        stats = strategy.build([_turn(1, "2026-01-06", "allergic to peanuts")])
        assert stats.n_llm_calls == 1
        assert stats.n_items_stored == 0
    finally:
        strategy.close()


def test_agentic_search_logs_tool_calls_and_stops_at_fifteen_steps():
    llm = ScriptedLLM(
        [
            tool_completion("grep_history", {"regex": "peanut"}),
            text_completion("allergic to peanuts"),
        ]
    )
    strategy = AgenticSearchStrategy(
        llm,
        reader_model="reader-model",
        encoder=KeywordEncoder(),
    )
    stats = strategy.build(
        [
            _turn(1, "2026-01-06", "allergic to peanuts"),
            _turn(2, "2026-03-01", "future-only note"),
        ]
    )
    assert stats.n_llm_calls == 0

    result = strategy.answer("What is the allergy?", "2026-02-01")

    assert result.answer == "allergic to peanuts"
    assert result.n_llm_calls == 2
    assert len(result.tool_calls) == 1
    assert result.tool_calls[0].name == "grep_history"
    assert "allergic to peanuts" in result.tool_calls[0].result_preview
    assert "future-only" not in result.tool_calls[0].result_preview

    capped = ScriptedLLM(
        [tool_completion("grep_history", {"regex": "peanut"}, call_id=f"c{i}") for i in range(15)]
    )
    capped_strategy = AgenticSearchStrategy(
        capped,
        reader_model="reader-model",
        encoder=KeywordEncoder(),
        max_steps=15,
    )
    capped_strategy.build([_turn(1, "2026-01-06", "allergic to peanuts")])
    capped_result = capped_strategy.answer("allergy", "2026-02-01")
    assert capped_result.n_llm_calls == 15
    assert len(capped.calls) == 15
    assert capped.calls[0]["tools"] is not None
    assert capped.calls[-1]["tools"] is None
    assert len(capped_result.tool_calls) == 14


def test_create_strategy_rejects_unknown_names():
    try:
        create_strategy("summary", llm=ScriptedLLM([]), reader_model="reader-model")
        raise AssertionError("unknown strategy should fail")
    except ValueError as exc:
        assert "summary" in str(exc)
