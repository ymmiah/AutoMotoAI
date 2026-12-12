"""The video edit plan an AI writes for Make a video, and the schema it must pass before anything is applied.

The planner (by default the built-in offline model, see mewlith/ai_tasks.py) answers with JSON: a title and a
list of shots, each with the spoken line, a picture description, the camera motion and, optionally, how long
the shot lasts and how it joins the next one. Its reply is untrusted text. :func:``validate_plan`` checks it
against :data:``PLAN_SCHEMA`` (types, lengths, ranges, the transition names the export knows, no extra keys);
a plan that fails is never applied - Director falls back to a draft made from the person's own words and says
why. Nothing in a plan is ever run.
"""

from __future__ import annotations

import json
import re
from typing import Any

TRANSITIONS = ("cut", "dissolve", "fade_black", "fade_white", "wipe_left", "wipe_right", "slide_left", "slide_right")
MAX_SHOTS = 24

PLAN_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "Mewlith video edit plan",
    "type": "object",
    "additionalProperties": False,
    "required": ["shots"],
    "properties": {
        "title": {"type": "string", "maxLength": 120},
        "shots": {
            "type": "array", "minItems": 1, "maxItems": MAX_SHOTS,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["picture"],
                "properties": {
                    "line": {"type": "string", "maxLength": 300},
                    "lang": {"type": "string", "maxLength": 12},
                    "picture": {"type": "string", "minLength": 1, "maxLength": 600},
                    "motion": {"type": "string", "maxLength": 200},
                    "seconds": {"type": "number", "minimum": 1, "maximum": 20},
                    "transition": {"type": "string", "enum": list(TRANSITIONS)},
                    "transition_s": {"type": "number", "minimum": 0.1, "maximum": 2},
                },
            },
        },
    },
}

_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def _text(v: Any) -> str:
    return re.sub(r"\s+", " ", _CTRL.sub(" ", v)).strip()


def _check(value: Any, schema: dict[str, Any], where: str, errors: list[str]) -> Any:
    """A small JSON Schema subset (object, array, string, number, enum, ranges, lengths, required,
    additionalProperties): enough for the plan, with no extra dependency. Returns the cleaned value."""
    t = schema.get("type")
    if t == "object":
        if not isinstance(value, dict):
            errors.append(f"{where} must be an object")
            return None
        props = schema.get("properties", {})
        for k in schema.get("required", []):
            if k not in value:
                errors.append(f"{where}.{k} is missing")
        if schema.get("additionalProperties") is False:
            for k in value:
                if k not in props:
                    errors.append(f"{where}.{str(k)[:30]} is not part of the plan")
        return {k: _check(v, props[k], f"{where}.{k}", errors) for k, v in value.items() if k in props}
    if t == "array":
        if not isinstance(value, list):
            errors.append(f"{where} must be a list")
            return None
        if len(value) < schema.get("minItems", 0):
            errors.append(f"{where} needs at least {schema['minItems']} item(s)")
        if len(value) > schema.get("maxItems", 10**9):
            errors.append(f"{where} has more than {schema['maxItems']} items")
        return [_check(v, schema["items"], f"{where}[{i}]", errors) for i, v in enumerate(value[: schema.get("maxItems", 10**9)])]
    if t == "string":
        if not isinstance(value, str):
            errors.append(f"{where} must be text")
            return None
        v = _text(value)
        if len(v) < schema.get("minLength", 0):
            errors.append(f"{where} is too short")
        if len(v) > schema.get("maxLength", 10**9):
            errors.append(f"{where} is longer than {schema['maxLength']} characters")
        if "enum" in schema and v not in schema["enum"]:
            errors.append(f"{where} must be one of {', '.join(schema['enum'])}")
        return v
    if t == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
            errors.append(f"{where} must be a number")
            return None
        if value < schema.get("minimum", float("-inf")) or value > schema.get("maximum", float("inf")):
            errors.append(f"{where} must be between {schema.get('minimum')} and {schema.get('maximum')}")
        return float(value)
    return value


def validate_plan(data: Any) -> tuple[dict[str, Any] | None, list[str]]:
    """(clean plan, []) when the plan passes the schema, else (None, the problems found)."""
    errors: list[str] = []
    clean = _check(data, PLAN_SCHEMA, "plan", errors)
    if errors:
        return None, errors[:8]
    return clean, []


def extract_json(text: str) -> Any:
    """The first JSON object in a model's reply (it may wrap it in prose or a code fence). None when there is none."""
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except ValueError:
        return None


def schema_text() -> str:
    """The schema as compact JSON, for the planner's system prompt."""
    return json.dumps(PLAN_SCHEMA["properties"], separators=(",", ":"))
