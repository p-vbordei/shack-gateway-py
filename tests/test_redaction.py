"""Tests for the sensitive-field redactor."""

from shack_gateway.redaction import Redactor, MASK


def redactor():
    return Redactor(["token", "password"])


def test_masks_top_level_sensitive_fields():
    out = redactor().redact({"token": "abc123", "path": "src/main.py"})
    assert out["token"] == MASK
    assert out["path"] == "src/main.py"


def test_masks_nested_and_case_insensitive():
    out = redactor().redact({
        "outer": {"Password": "hunter2", "ok": 1},
        "list": [{"TOKEN": "t"}],
    })
    assert out["outer"]["Password"] == MASK
    assert out["outer"]["ok"] == 1
    assert out["list"][0]["TOKEN"] == MASK


def test_unaffected_values_are_preserved():
    inp = {"count": 3, "items": ["a", "b"]}
    assert redactor().redact(inp) == inp
