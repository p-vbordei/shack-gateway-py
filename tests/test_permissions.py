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
