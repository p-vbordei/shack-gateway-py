"""Sensitive-field redaction for log output."""

from __future__ import annotations

from typing import Any

MASK = "***REDACTED***"


class Redactor:
    def __init__(self, fields: list[str]) -> None:
        self._fields = {f.lower() for f in fields}

    def redact(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {
                k: MASK if k.lower() in self._fields else self.redact(v)
                for k, v in value.items()
            }
        elif isinstance(value, list):
            return [self.redact(item) for item in value]
        return value
