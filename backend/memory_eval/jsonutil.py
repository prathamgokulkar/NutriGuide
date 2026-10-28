"""Parse JSON objects from model text that may include a fence."""

import json
import re


def parse_json_object(text: str) -> dict:
    """Return the first JSON object found in ``text``.

    Raises:
        ValueError: The text does not contain a JSON object.
        json.JSONDecodeError: The object text is not valid JSON.
    """
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end < start:
        raise ValueError("model text did not contain a JSON object")
    payload = json.loads(cleaned[start : end + 1])
    if not isinstance(payload, dict):
        raise ValueError("JSON value was not an object")
    return payload
