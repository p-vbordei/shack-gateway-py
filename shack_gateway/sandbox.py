"""Workspace sandbox: confines path arguments to the configured root."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any


PATH_KEYS = [
    "path",
    "paths",
    "file_path",
    "filePath",
    "notebook_path",
    "notebookPath",
    "directory",
    "dir",
    "cwd",
    "source",
    "destination",
]


def _normalize_path(p: Path) -> Path:
    """Lexically normalize a path without touching the filesystem."""
    parts: list[str] = []
    for part in p.parts:
        if part == "..":
            if parts and parts[-1] not in ("", "/"):
                parts.pop()
        elif part == ".":
            pass
        else:
            parts.append(part)
    if not parts:
        return Path(".")
    result = Path(parts[0])
    for part in parts[1:]:
        result = result / part
    return result


class WorkspaceSandbox:
    def __init__(self, root: str) -> None:
        resolved = Path(root).resolve()
        if not resolved.exists():
            raise OSError(f"workspace_root does not exist: {root}")
        self._root = resolved

    def validate_path(self, target: str) -> Path:
        p = Path(target)
        if not p.is_absolute():
            p = self._root / p

        # Resolve symlinks where possible; fall back to lexical normalization.
        if p.exists():
            canon = p.resolve()
        elif p.parent.exists():
            canon = p.parent.resolve() / p.name
        else:
            canon = _normalize_path(p.resolve())

        try:
            canon.relative_to(self._root)
        except ValueError:
            raise ValueError(
                f"directory traversal blocked: {canon} is outside workspace root {self._root}"
            )
        return canon

    def validate_tool_arguments(self, arguments: Any) -> None:
        if not isinstance(arguments, dict):
            return
        for key in PATH_KEYS:
            val = arguments.get(key)
            if isinstance(val, str):
                self.validate_path(val)
            elif isinstance(val, list):
                for item in val:
                    if isinstance(item, str):
                        self.validate_path(item)
