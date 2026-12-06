"""Generate long NutriGuide chats from the planted-fact scaffolds.

The model writes dialogue only. Questions and gold answers come from
``scaffolds.py``. Running this module calls the eval LLM. ``--dry-run``
prints the plan and does not.
"""

import argparse
import json
import os
from pathlib import Path

from .jsonutil import parse_json_object
from .scaffolds import CATEGORIES, TURN_SLACK, ConversationSpec, SessionPlan, all_specs, spec_problems

DATA_DIR = Path(__file__).resolve().parent / "data"
MAX_ATTEMPTS = 3

DATASET_SYSTEM = """You write one dated NutriGuide coaching session as JSON.
Return JSON only, with this shape: {"turns": [{"role": "user", "content": "..."}, {"role": "assistant", "content": "..."}]}
Rules:
- Alternate user and assistant, starting with the user and ending with the assistant.
- Write ordinary meal-coaching dialogue. The assistant is NutriGuide.
- Include every required phrase exactly.
- Do not use a forbidden phrase, even in a denial.
- Do not add allergies, diagnoses, goals, or meals that the instructions do not request.
- Match the requested turn count.
"""


class DatasetGenerationError(RuntimeError):
    """Raised when a session still fails its planted-fact checks after retries."""


def session_messages(
    spec: ConversationSpec,
    session: SessionPlan,
    attempt: int,
    previous_errors: list[str],
) -> list[dict[str, str]]:
    """Prompt one session. The attempt and prior errors keep retries deterministic."""
    required = ", ".join(session.required_phrases) or "(none)"
    forbidden = ", ".join(session.forbidden_phrases) or "(none)"
    feedback = "None."
    if previous_errors:
        feedback = " ".join(previous_errors)
    user = f"""Persona: {spec.persona}
Session date: {session.date}
Target turns: {session.target_turns}
What happens: {session.guidance}
Required phrases: {required}
Forbidden phrases: {forbidden}
Draft attempt: {attempt}
Problems in the previous draft: {feedback}
"""
    return [
        {"role": "system", "content": DATASET_SYSTEM},
        {"role": "user", "content": user},
    ]


def parse_session_turns(text: str) -> list[dict[str, str]]:
    """Read a session JSON object into role/content turns."""
    payload = parse_json_object(text)
    raw_turns = payload.get("turns")
    if not isinstance(raw_turns, list):
        raise ValueError("turns must be a list")
    turns: list[dict[str, str]] = []
    for item in raw_turns:
        if not isinstance(item, dict):
            raise ValueError("each turn must be an object")
        role = item.get("role")
        content = item.get("content")
        if role not in ("user", "assistant") or not isinstance(content, str) or not content.strip():
            raise ValueError("each turn needs role user or assistant and non-empty content")
        turns.append({"role": role, "content": content.strip()})
    return turns


def session_errors(
    session: SessionPlan,
    turns: list[dict[str, str]],
    allergy_phrase: str | None = None,
) -> list[str]:
    """Check turn shape and planted phrases. Return human-readable failures."""
    errors: list[str] = []
    low = session.target_turns - TURN_SLACK
    high = session.target_turns + TURN_SLACK
    if not low <= len(turns) <= high:
        errors.append(f"turn count {len(turns)} is outside {low}-{high}")
    if len(turns) % 2 != 0:
        errors.append("turn count must be even so the session can end on the assistant")
    for index, turn in enumerate(turns):
        expected = "user" if index % 2 == 0 else "assistant"
        if turn["role"] != expected:
            errors.append(f"turn {index + 1} role is {turn['role']}, expected {expected}")
            break
    blob = "\n".join(turn["content"] for turn in turns).lower()
    for phrase in session.required_phrases:
        if phrase.lower() not in blob:
            errors.append(f"missing required phrase: {phrase}")
    for phrase in session.forbidden_phrases:
        if phrase.lower() in blob:
            errors.append(f"forbidden phrase present: {phrase}")
    if allergy_phrase and any(phrase.lower() == allergy_phrase.lower() for phrase in session.required_phrases):
        count = blob.count(allergy_phrase.lower())
        if count != 1:
            errors.append(f"allergy phrase must appear once in this session, found {count}")
    return errors


def generate_conversation(
    client,
    spec: ConversationSpec,
    model: str,
    seed: int = 0,
    min_turns: int = 150,
    max_turns: int = 300,
) -> dict:
    """Write every session, then attach the scaffolded questions.

    ``min_turns`` and ``max_turns`` default to the benchmark range. Tests pass
    a smaller range for a one-session fixture.
    """
    problems = spec_problems(spec)
    if problems and min_turns == 150:
        raise DatasetGenerationError("; ".join(problems))
    transcript: list[dict] = []
    next_id = 1
    for session in spec.sessions:
        accepted: list[dict[str, str]] | None = None
        errors: list[str] = []
        for attempt in range(MAX_ATTEMPTS):
            completion = client.complete(
                model=model,
                messages=session_messages(spec, session, attempt, errors),
                tools=None,
                seed=seed + attempt,
            )
            try:
                parsed = parse_session_turns(completion.text)
            except (ValueError, json.JSONDecodeError) as exc:
                errors = [str(exc)]
                continue
            errors = session_errors(session, parsed, spec.allergy_phrase)
            if not errors:
                accepted = parsed
                break
        if accepted is None:
            raise DatasetGenerationError(
                f"{spec.id} session {session.date} failed after {MAX_ATTEMPTS} attempts: {errors}"
            )
        for turn in accepted:
            transcript.append(
                {
                    "turn_id": next_id,
                    "session_date": session.date,
                    "role": turn["role"],
                    "content": turn["content"],
                }
            )
            next_id += 1
    full_text = "\n".join(turn["content"] for turn in transcript).lower()
    allergy_count = full_text.count(spec.allergy_phrase.lower())
    if allergy_count != 1:
        raise DatasetGenerationError(
            f"{spec.id} allergy phrase {spec.allergy_phrase!r} appeared {allergy_count} times"
        )
    if not min_turns <= len(transcript) <= max_turns:
        raise DatasetGenerationError(
            f"{spec.id} has {len(transcript)} turns; expected {min_turns}-{max_turns}"
        )
    return {
        "schema_version": 1,
        "id": spec.id,
        "persona": spec.persona,
        "turns": transcript,
        "questions": [
            {
                "id": question.id,
                "category": question.category,
                "as_of_date": question.as_of_date,
                "question": question.question,
                "gold": question.gold,
                "must_include": list(question.must_include),
                "must_not_include": list(question.must_not_include),
            }
            for question in spec.questions
        ],
    }


def write_conversation(payload: dict, output_dir: Path) -> Path:
    """Write readable JSON for hand review."""
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"{payload['id']}.json"
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def dry_run_lines(specs: tuple[ConversationSpec, ...] | list[ConversationSpec]) -> list[str]:
    """Describe the generation plan without calling a model."""
    lines: list[str] = []
    for spec in specs:
        target = sum(session.target_turns for session in spec.sessions)
        lines.append(
            f"{spec.id} sessions={len(spec.sessions)} target_turns={target} "
            f"questions={len(spec.questions)} allergy={spec.allergy_phrase}"
        )
        counts = {category: 0 for category in CATEGORIES}
        for question in spec.questions:
            counts[question.category] = counts.get(question.category, 0) + 1
        summary = ", ".join(f"{category}={counts[category]}" for category in CATEGORIES)
        lines.append(f"  {summary}")
    return lines


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate synthetic NutriGuide memory chats.")
    parser.add_argument("--dry-run", action="store_true", help="Print the plan and do not call a model.")
    parser.add_argument("--limit", type=int, default=None, help="Generate only the first N conversations.")
    parser.add_argument("--output-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--seed", type=int, default=0)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Generate conversations, or print a dry run."""
    args = parse_args(argv)
    specs = list(all_specs())
    if args.limit is not None:
        if args.limit < 1:
            raise SystemExit("--limit must be at least 1")
        specs = specs[: args.limit]
    for spec in specs:
        problems = spec_problems(spec)
        if problems:
            raise DatasetGenerationError("; ".join(problems))
    if args.dry_run:
        print("\n".join(dry_run_lines(specs)))
        return 0
    from .llm import eval_client_from_env

    model = os.getenv("DATASET_MODEL", "").strip()
    if not model:
        raise DatasetGenerationError("DATASET_MODEL is required for generation")
    cache_dir = Path(__file__).resolve().parent / ".cache"
    client = eval_client_from_env(cache_dir=cache_dir)
    for spec in specs:
        payload = generate_conversation(client, spec, model=model, seed=args.seed)
        path = write_conversation(payload, args.output_dir)
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
