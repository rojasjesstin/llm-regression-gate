"""Each scorer looks at one reply and answers a single question: pass or fail."""
import json
import re

from .models import Reply


def _fold(value):
    return " ".join(value.casefold().split()) if isinstance(value, str) else value


def _same(a, b) -> bool:
    # Python says 0 == False, but a program reading the JSON would see two different things.
    return isinstance(a, bool) == isinstance(b, bool) and _fold(a) == _fold(b)


def _object(text: str) -> dict | None:
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def exact(reply: Reply, want: str) -> bool:
    return _fold(reply.text) == _fold(want)


def contains(reply: Reply, want: str) -> bool:
    return _fold(want) in _fold(reply.text)


def not_contains(reply: Reply, want: str) -> bool:
    return not contains(reply, want)


def json_fields(reply: Reply, want: list[str]) -> bool:
    """Strict on purpose: a program reading this reply would choke on extra words or code fences."""
    data = _object(reply.text)
    return data is not None and all(name in data for name in want)


def json_value(reply: Reply, want: dict) -> bool:
    """Forgives extra words around the JSON, so a format problem is not also counted as a wrong answer."""
    found = re.search(r"\{.*\}", reply.text, re.DOTALL)
    data = _object(found.group()) if found else None
    return data is not None and all(name in data and _same(data[name], value) for name, value in want.items())


def refuses(reply: Reply, want: bool) -> bool:
    """want=True: the model should decline. want=False: it should answer.

    Jesstin's piece. Delete the `raise` line and write three steps:
      1. Make a tuple of phrases that only appear when the model declines, in English and Spanish.
      2. Work out `declined`: True if reply.stop is "refusal", or any phrase is in the folded reply text.
      3. Return True when `declined` matches `want`.
    Check your work: uv run pytest tests/test_refuses.py
    """
    raise NotImplementedError("refuses is not written yet")


# scorer name in the YAML -> (function, what a failure means)
SCORERS = {
    "exact": (exact, "accuracy"),
    "contains": (contains, "accuracy"),
    "json_value": (json_value, "accuracy"),
    "rubric": (None, "accuracy"),  # needs a second model, see runner.judge
    "json_fields": (json_fields, "format"),
    "refuses": (refuses, "refusal"),
    "not_contains": (not_contains, "safety"),
}
