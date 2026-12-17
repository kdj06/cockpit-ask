"""Check the agent's reply before the page sees it.

A reply that is not valid against trism/answer.schema.json, or breaks one of the extra rules
below, becomes a plain text answer, so a bad reply can never break the page.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

from jsonschema import Draft202012Validator

SCHEMA_PATH = Path(__file__).resolve().parents[1] / "trism" / "answer.schema.json"
VALIDATOR = Draft202012Validator(json.loads(SCHEMA_PATH.read_text(encoding="utf-8")))
FALLBACK_TEXT = "The answer could not be shown as a chart or table. Please try asking again."
MAX_FALLBACK_CHARS = 800


def _strip_code_fence(content: str) -> str:
    """Models sometimes wrap JSON in ```json ... ``` despite being told not to."""
    match = re.fullmatch(r"\s*```(?:json)?\s*(.*?)\s*```\s*", content, flags=re.S)
    return match.group(1) if match else content.strip()


def _all_numbers_finite(value) -> bool:
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, dict):
        return all(_all_numbers_finite(v) for v in value.values())
    if isinstance(value, list):
        return all(_all_numbers_finite(v) for v in value)
    return True


def extra_rule_errors(answer: dict) -> list[str]:
    """Rules a JSON Schema can't express: matching lengths and real numbers."""
    errors = []
    chart = answer.get("chart")
    if chart:
        for series in chart["series"]:
            if len(series["data"]) != len(chart["labels"]):
                errors.append(f"series '{series['name']}' has {len(series['data'])} values for {len(chart['labels'])} labels")
    table = answer.get("table")
    if table:
        for i, row in enumerate(table["rows"]):
            if len(row) != len(table["columns"]):
                errors.append(f"table row {i + 1} has {len(row)} cells for {len(table['columns'])} columns")
    if not _all_numbers_finite(answer):
        errors.append("an answer number is not a finite number")
    return errors


def text_answer(text: str, title: str = "Answer") -> dict:
    return {"version": 1, "view": "text", "title": title, "text": text}


def check_reply(content: str) -> tuple[dict, list[str]]:
    """Return (answer to show, problems found). No problems means the agent's answer is used as is."""
    raw = _strip_code_fence(content or "")
    try:
        answer = json.loads(raw)
    except ValueError:
        text = raw[:MAX_FALLBACK_CHARS] if raw else FALLBACK_TEXT
        return text_answer(text), ["reply is not JSON"]

    if not isinstance(answer, dict):
        return text_answer(FALLBACK_TEXT), ["reply is not a JSON object"]

    problems = [e.message for e in VALIDATOR.iter_errors(answer)]
    if not problems:
        problems = extra_rule_errors(answer)
    if problems:
        text = answer.get("text") if isinstance(answer.get("text"), str) and answer["text"].strip() else FALLBACK_TEXT
        title = answer.get("title") if isinstance(answer.get("title"), str) and answer["title"].strip() else "Answer"
        return text_answer(text[:MAX_FALLBACK_CHARS], title[:120]), problems
    return answer, []
