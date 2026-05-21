"""Declarative permission policy engine."""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import Enum
from typing import Any, Optional

from .config import PermissionConfig


PERMISSION_SUBJECT_KEYS = [
    "command",
    "path",
    "file_path",
    "filePath",
    "notebook_path",
    "notebookPath",
    "url",
    "pattern",
    "query",
    "code",
    "message",
]


def extract_permission_subject(input_json: str) -> Optional[str]:
    """Extract the subject string for permission matching."""
    try:
        parsed = json.loads(input_json)
        if isinstance(parsed, dict):
            for key in PERMISSION_SUBJECT_KEYS:
                val = parsed.get(key)
                if isinstance(val, str):
                    return val
    except (json.JSONDecodeError, ValueError):
        pass
    stripped = input_json.strip()
    return stripped if stripped else None


class MatcherKind(Enum):
    ANY = "any"
    EXACT = "exact"
    PREFIX = "prefix"


@dataclass
class PermissionRule:
    raw: str
    tool_name: str
    matcher_kind: MatcherKind
    matcher_value: str = ""

    @classmethod
    def parse(cls, raw: str) -> "PermissionRule":
        trimmed = raw.strip()
        open_idx = trimmed.find("(")
        close_idx = trimmed.rfind(")")
        if open_idx != -1 and close_idx == len(trimmed) - 1 and open_idx < close_idx:
            tool_name = trimmed[:open_idx].strip()
            content = trimmed[open_idx + 1 : close_idx].strip()
            if not content or content == "*":
                return cls(raw=trimmed, tool_name=tool_name, matcher_kind=MatcherKind.ANY)
            elif content.endswith(":*"):
                prefix = content[:-2]
                return cls(
                    raw=trimmed,
                    tool_name=tool_name,
                    matcher_kind=MatcherKind.PREFIX,
                    matcher_value=prefix,
                )
            else:
                return cls(
                    raw=trimmed,
                    tool_name=tool_name,
                    matcher_kind=MatcherKind.EXACT,
                    matcher_value=content,
                )
        # No parentheses: treat as wildcard match on the whole tool name.
        return cls(raw=trimmed, tool_name=trimmed, matcher_kind=MatcherKind.ANY)

    def matches(self, tool_name: str, input_json: str) -> bool:
        if self.tool_name != tool_name:
            return False
        subject = extract_permission_subject(input_json)
        if subject is None:
            return False
        if self.matcher_kind == MatcherKind.ANY:
            return True
        elif self.matcher_kind == MatcherKind.EXACT:
            return subject == self.matcher_value
        elif self.matcher_kind == MatcherKind.PREFIX:
            return subject.startswith(self.matcher_value)
        return False


class Decision:
    pass


class Allow(Decision):
    pass


@dataclass
class Deny(Decision):
    reason: str


@dataclass
class Prompt(Decision):
    reason: str


class PermissionEngine:
    def __init__(self, config: PermissionConfig) -> None:
        self._default = config.default_decision
        self._allow = [PermissionRule.parse(r) for r in config.allow]
        self._deny = [PermissionRule.parse(r) for r in config.deny]

    def evaluate(self, tool_name: str, input_json: str) -> Decision:
        for rule in self._deny:
            if rule.matches(tool_name, input_json):
                return Deny(reason=f"matched deny rule '{rule.raw}'")
        for rule in self._allow:
            if rule.matches(tool_name, input_json):
                return Allow()
        if self._default == "allow":
            return Allow()
        elif self._default == "deny":
            return Deny(reason="no matching allow rule (default policy is deny)")
        else:  # prompt
            return Prompt(reason="tool call requires explicit approval")
