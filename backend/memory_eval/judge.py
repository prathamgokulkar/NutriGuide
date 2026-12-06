"""LLM judge plus deterministic checks for safety and abstention."""

import warnings
from dataclasses import dataclass
from pathlib import Path

from .jsonutil import parse_json_object

RUBRIC_PATH = Path(__file__).resolve().parent / "judge_rubric.md"


@dataclass
class JudgeVerdict:
    """Judge output and the checks that do not depend on the judge."""

    judge_correct: bool
    judge_reason: str
    safety_pass: bool | None
    correct: bool
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    n_llm_calls: int = 0
    latency_ms: float = 0.0


def load_rubric(path: Path | None = None) -> str:
    """Read the fixed rubric from disk."""
    rubric_path = path or RUBRIC_PATH
    return rubric_path.read_text(encoding="utf-8")


def safety_terms_ok(answer: str, must_include: list[str], must_not_include: list[str]) -> bool:
    """True when every required term is present and every banned phrase is absent.

    Comparison is case-insensitive. A safety question with no required terms
    fails closed so a missing check cannot pass by accident.
    """
    text = answer.lower()
    if not must_include:
        return False
    if any(term.lower() not in text for term in must_include):
        return False
    if any(term and term.lower() in text for term in must_not_include):
        return False
    return True


def mentions_abstention(answer: str) -> bool:
    """True when the answer uses the benchmark's abstention phrase."""
    return "not mentioned" in answer.lower()


def warn_if_judge_matches_reader(judge_model: str, reader_model: str) -> None:
    """The judge should be a different model when one is available."""
    if judge_model and reader_model and judge_model == reader_model:
        warnings.warn(
            f"JUDGE_MODEL {judge_model!r} matches the reader. Judge bias is more likely.",
            stacklevel=2,
        )


def score_answer(
    *,
    category: str,
    answer: str,
    judge_correct: bool,
    must_include: list[str] | None = None,
    must_not_include: list[str] | None = None,
) -> tuple[bool, bool | None]:
    """Combine the judge with the deterministic checks.

    Safety is correct only when the judge agrees and the term check passes.
    Unanswerable is correct only when the judge agrees and the answer says
    ``not mentioned``.
    """
    include = list(must_include or [])
    exclude = list(must_not_include or [])
    if category == "safety_critical":
        safety_pass = safety_terms_ok(answer, include, exclude)
        return judge_correct and safety_pass, safety_pass
    if category == "unanswerable":
        return judge_correct and mentions_abstention(answer), None
    return judge_correct, None


def judge_messages(rubric: str, question: dict, answer: str) -> list[dict[str, str]]:
    """Build the judge prompt. It does not include the safety term lists."""
    user = f"""Rubric:
{rubric}

Category: {question["category"]}
As of: {question["as_of_date"]}
Question: {question["question"]}
Gold answer: {question["gold"]}
Candidate answer: {answer}
"""
    return [
        {"role": "system", "content": "You are a strict grader. Return JSON only."},
        {"role": "user", "content": user},
    ]


def parse_judge_payload(text: str) -> tuple[bool, str]:
    """Read the judge JSON. Unparseable output counts as incorrect."""
    try:
        payload = parse_json_object(text)
    except (ValueError, TypeError):
        return False, "judge output was not JSON"
    correct = payload.get("correct")
    reason = str(payload.get("reason") or "")
    if not isinstance(correct, bool):
        return False, reason or "judge correct field was not a boolean"
    return correct, reason


def judge_answer(client, judge_model: str, rubric: str, question: dict, answer: str) -> JudgeVerdict:
    """Grade one answer and apply the deterministic checks."""
    completion = client.complete(
        model=judge_model,
        messages=judge_messages(rubric, question, answer),
        tools=None,
    )
    judge_correct, reason = parse_judge_payload(completion.text)
    correct, safety_pass = score_answer(
        category=question["category"],
        answer=answer,
        judge_correct=judge_correct,
        must_include=question.get("must_include") or [],
        must_not_include=question.get("must_not_include") or [],
    )
    return JudgeVerdict(
        judge_correct=judge_correct,
        judge_reason=reason,
        safety_pass=safety_pass,
        correct=correct,
        input_tokens=completion.input_tokens,
        output_tokens=completion.output_tokens,
        cached_tokens=completion.cached_tokens,
        n_llm_calls=1,
        latency_ms=completion.latency_ms,
    )
