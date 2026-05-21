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


def test_null_and_boolean_preserved():
    inp = {"active": True, "value": None, "score": 3.14}
    assert redactor().redact(inp) == inp


def test_empty_object_preserved():
    assert redactor().redact({}) == {}


def test_scalar_not_in_object_returned_unchanged():
    assert redactor().redact(42) == 42
    assert redactor().redact("hello") == "hello"


def test_deeply_nested_sensitive_field_masked():
    inp = {"level1": {"level2": {"token": "deep_secret", "safe": "visible"}}}
    out = redactor().redact(inp)
    assert out["level1"]["level2"]["token"] == MASK
    assert out["level1"]["level2"]["safe"] == "visible"


def test_array_at_top_level_redacted_recursively():
    inp = [{"password": "p1"}, {"other": "ok"}]
    out = redactor().redact(inp)
    assert out[0]["password"] == MASK
    assert out[1]["other"] == "ok"


def test_no_fields_configured_leaves_everything():
    r = Redactor([])
    inp = {"token": "abc", "password": "secret"}
    assert r.redact(inp) == inp


def test_case_insensitive_all_variants():
    r = Redactor(["token"])
    for key in ("TOKEN", "Token", "tOkEn"):
        out = r.redact({key: "secret"})
        assert out[key] == MASK, f"key '{key}' should be masked"


def test_original_dict_not_mutated():
    inp = {"token": "abc", "other": 1}
    original_copy = dict(inp)
    redactor().redact(inp)
    assert inp == original_copy, "redact should not mutate the original dict"
