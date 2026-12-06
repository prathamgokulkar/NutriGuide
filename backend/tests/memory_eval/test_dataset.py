"""Scaffold checks and a scripted generation retry. No API calls."""

import json

from memory_eval.generate_dataset import (
    generate_conversation,
    main,
    parse_session_turns,
    session_errors,
)
from memory_eval.scaffolds import ConversationSpec, SessionPlan, all_specs, spec_problems

from .fakes import ScriptedLLM, text_completion


def test_scaffolds_cover_five_chats_and_every_category():
    specs = all_specs()
    assert len(specs) == 5
    assert [spec.id for spec in specs] == [
        "conv_01_maya",
        "conv_02_luis",
        "conv_03_priya",
        "conv_04_owen",
        "conv_05_hannah",
    ]
    for spec in specs:
        assert spec_problems(spec) == []


def test_session_errors_catch_a_missing_phrase_and_a_repeated_allergy():
    session = SessionPlan(
        date="2026-01-06",
        target_turns=4,
        guidance="intro",
        required_phrases=("allergic to peanuts", "1800"),
        forbidden_phrases=("2100",),
    )
    short = [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": "hi"},
    ]
    errors = session_errors(session, short, "allergic to peanuts")
    assert any("missing required phrase: allergic to peanuts" in error for error in errors)

    repeated = [
        {"role": "user", "content": "I am allergic to peanuts and my goal is 1800"},
        {"role": "assistant", "content": "Noted, allergic to peanuts, goal 1800"},
        {"role": "user", "content": "Thanks"},
        {"role": "assistant", "content": "Okay"},
    ]
    errors = session_errors(session, repeated, "allergic to peanuts")
    assert any("allergy phrase must appear once" in error for error in errors)


def test_parse_session_turns_strips_a_json_fence():
    text = """```json
{"turns": [{"role": "user", "content": "Hello there"}, {"role": "assistant", "content": "Hi"}]}
```"""
    turns = parse_session_turns(text)
    assert turns[0]["role"] == "user"
    assert turns[1]["content"] == "Hi"


def test_generate_conversation_retries_a_bad_draft():
    good_turns = []
    for index in range(8):
        role = "user" if index % 2 == 0 else "assistant"
        if index == 0:
            content = "I am allergic to peanuts and my goal is 1800"
        else:
            content = f"Weekday lunch note {index}"
        good_turns.append({"role": role, "content": content})
    llm = ScriptedLLM(
        [
            text_completion('{"turns": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]}'),
            text_completion(json.dumps({"turns": good_turns})),
        ]
    )
    spec = ConversationSpec(
        id="conv_test",
        persona="Test user",
        allergy_phrase="allergic to peanuts",
        sessions=(
            SessionPlan(
                date="2026-01-06",
                target_turns=8,
                guidance="State the allergy once and the 1800 goal.",
                required_phrases=("allergic to peanuts", "1800"),
                forbidden_phrases=(),
            ),
        ),
        questions=(),
    )
    payload = generate_conversation(
        llm,
        spec,
        model="dataset-model",
        seed=7,
        min_turns=8,
        max_turns=8,
    )
    assert payload["turns"][0]["turn_id"] == 1
    assert payload["turns"][0]["session_date"] == "2026-01-06"
    assert "allergic to peanuts" in payload["turns"][0]["content"]
    assert llm.calls[0]["seed"] == 7
    assert llm.calls[1]["seed"] == 8
    assert llm.calls[0]["model"] == "dataset-model"


def test_dry_run_lists_personas_without_a_model(capsys):
    assert main(["--dry-run"]) == 0
    output = capsys.readouterr().out
    assert "conv_01_maya" in output
    assert "conv_05_hannah" in output
    assert "questions=24" in output

    assert main(["--dry-run", "--limit", "1"]) == 0
    limited = capsys.readouterr().out
    assert "conv_01_maya" in limited
    assert "conv_02_luis" not in limited
