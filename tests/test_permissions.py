"""Tests for the declarative permission engine."""

import pytest
from shack_gateway.config import PermissionConfig
from shack_gateway.permissions import (
    PermissionEngine,
    PermissionRule,
    MatcherKind,
    Allow,
    Deny,
    Prompt,
    extract_permission_subject,
)


def test_rule_parsing_prefix():
    rule = PermissionRule.parse("bash(rm -rf:*)")
    assert rule.tool_name == "bash"
    assert rule.matcher_kind == MatcherKind.PREFIX
    assert rule.matcher_value == "rm -rf"


def test_rule_parsing_any():
    rule = PermissionRule.parse("git(*)")
    assert rule.tool_name == "git"
    assert rule.matcher_kind == MatcherKind.ANY


def test_rule_parsing_exact():
    rule = PermissionRule.parse("git(checkout)")
    assert rule.tool_name == "git"
    assert rule.matcher_kind == MatcherKind.EXACT
    assert rule.matcher_value == "checkout"


def test_rule_matching_prefix():
    rule = PermissionRule.parse("bash(rm -rf:*)")
    assert rule.matches("bash", '{"command": "rm -rf /usr/bin"}')
    assert not rule.matches("bash", '{"command": "ls -la"}')
    assert not rule.matches("git", '{"command": "rm -rf"}')


def test_deny_rule_wins_over_default_allow():
    cfg = PermissionConfig(
        default_decision="allow",
        allow=[],
        deny=["fs__write(rm -rf:*)"],
    )
    engine = PermissionEngine(cfg)
    result = engine.evaluate("fs__write", '{"command": "rm -rf /"}')
    assert isinstance(result, Deny)
    assert "matched deny rule" in result.reason

    result2 = engine.evaluate("fs__write", '{"command": "ls"}')
    assert isinstance(result2, Allow)


def test_default_deny_requires_explicit_allow():
    cfg = PermissionConfig(
        default_decision="deny",
        allow=["fs__read(*)"],
        deny=[],
    )
    engine = PermissionEngine(cfg)
    result = engine.evaluate("fs__read", '{"path": "a.txt"}')
    assert isinstance(result, Allow)

    result2 = engine.evaluate("fs__write", '{"path": "a.txt"}')
    assert isinstance(result2, Deny)


def test_default_prompt_when_unmatched():
    cfg = PermissionConfig(default_decision="prompt", allow=[], deny=[])
    engine = PermissionEngine(cfg)
    result = engine.evaluate("anything", '{"path": "a.txt"}')
    assert isinstance(result, Prompt)


def test_rule_without_parens_treated_as_any():
    rule = PermissionRule.parse("fs__read")
    assert rule.tool_name == "fs__read"
    assert rule.matcher_kind == MatcherKind.ANY


def test_empty_parens_treated_as_any():
    rule = PermissionRule.parse("bash()")
    assert rule.tool_name == "bash"
    assert rule.matcher_kind == MatcherKind.ANY


def test_exact_rule_does_not_match_different_subject():
    rule = PermissionRule.parse("git(checkout)")
    assert not rule.matches("git", '{"command": "merge"}')
    assert rule.matches("git", '{"command": "checkout"}')


def test_rule_does_not_match_different_tool():
    rule = PermissionRule.parse("git(*)")
    assert not rule.matches("bash", '{"command": "anything"}')


def test_extract_subject_url_key():
    subject = extract_permission_subject('{"url": "https://example.com"}')
    assert subject == "https://example.com"


def test_extract_subject_query_key():
    subject = extract_permission_subject('{"query": "select 1"}')
    assert subject == "select 1"


def test_extract_subject_empty_string_returns_none():
    assert extract_permission_subject("") is None
    assert extract_permission_subject("   ") is None


def test_extract_subject_empty_object_returns_raw():
    # Empty JSON object has no known keys — falls back to raw trimmed input.
    subject = extract_permission_subject("{}")
    assert subject == "{}"


def test_deny_wins_over_allow_for_same_pattern():
    cfg = PermissionConfig(
        default_decision="allow",
        allow=["dangerous(*)"],
        deny=["dangerous(*)"],
    )
    engine = PermissionEngine(cfg)
    result = engine.evaluate("dangerous", '{"command": "x"}')
    assert isinstance(result, Deny)


def test_deny_reason_mentions_matched_rule():
    cfg = PermissionConfig(
        default_decision="allow",
        allow=[],
        deny=["fs__write(rm -rf:*)"],
    )
    engine = PermissionEngine(cfg)
    result = engine.evaluate("fs__write", '{"command": "rm -rf /"}')
    assert isinstance(result, Deny)
    assert "fs__write(rm -rf:*)" in result.reason


def test_default_deny_reason_is_descriptive():
    cfg = PermissionConfig(default_decision="deny", allow=[], deny=[])
    engine = PermissionEngine(cfg)
    result = engine.evaluate("any_tool", '{"path": "x"}')
    assert isinstance(result, Deny)
    assert "default" in result.reason.lower() or "no matching" in result.reason.lower()


def test_prompt_reason_is_descriptive():
    cfg = PermissionConfig(default_decision="prompt", allow=[], deny=[])
    engine = PermissionEngine(cfg)
    result = engine.evaluate("tool", '{"path": "x"}')
    assert isinstance(result, Prompt)
    assert result.reason
