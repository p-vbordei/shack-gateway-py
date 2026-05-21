"""Pre/post tool-use hook runner."""

from __future__ import annotations

import json
import subprocess
from typing import Any, Optional, Tuple


class HookRunner:
    def __init__(
        self,
        pre_tool_use_command: Optional[str],
        post_tool_use_command: Optional[str],
    ) -> None:
        self._pre = pre_tool_use_command
        self._post = post_tool_use_command

    def run_pre_tool_use(
        self, tool_name: str, tool_input: str
    ) -> Tuple[Optional[str], str]:
        """
        Returns (permission_decision_or_None, final_input_json).
        Raises RuntimeError with a reason string if the hook blocks the call.
        """
        if not self._pre:
            return None, tool_input

        payload = {
            "hook_event_name": "PreToolUse",
            "tool_name": tool_name,
            "tool_input": _parse_or_raw(tool_input),
            "tool_input_json": tool_input,
        }
        resp = _invoke_hook(self._pre, payload)
        if resp is None:
            return None, tool_input

        override_decision: Optional[str] = None
        final_input = tool_input

        specific = resp.get("hookSpecificOutput")
        if isinstance(specific, dict):
            dec = specific.get("permissionDecision")
            if dec in ("allow", "deny", "ask"):
                override_decision = dec
            updated = specific.get("updatedInput")
            if updated is not None:
                final_input = json.dumps(updated)

        return override_decision, final_input

    def run_post_tool_use(
        self,
        tool_name: str,
        tool_input: str,
        tool_result: Any,
        result_is_error: bool,
    ) -> None:
        """Raises RuntimeError if the hook rejects the result."""
        if not self._post:
            return

        payload = {
            "hook_event_name": "PostToolUse",
            "tool_name": tool_name,
            "tool_input": _parse_or_raw(tool_input),
            "tool_response": tool_result,
            "tool_result_is_error": result_is_error,
        }
        _invoke_hook(self._post, payload)


def _parse_or_raw(input_str: str) -> Any:
    try:
        return json.loads(input_str)
    except (json.JSONDecodeError, ValueError):
        return {"raw": input_str}


def _invoke_hook(cmd_str: str, payload: dict) -> Optional[dict]:
    """
    Spawns cmd_str via sh -c, pipes JSON payload on stdin.
    Returns parsed JSON response dict, or None for empty stdout.
    Raises RuntimeError to signal a blocked call.
    """
    try:
        proc = subprocess.run(
            ["sh", "-c", cmd_str],
            input=json.dumps(payload).encode(),
            capture_output=True,
            timeout=30,
        )
    except Exception as e:
        raise RuntimeError(f"failed to spawn hook: {e}") from e

    exit_code = proc.returncode
    stderr_str = proc.stderr.decode(errors="replace").strip()
    stdout_str = proc.stdout.decode(errors="replace").strip()

    # Exit code 2 is the canonical block signal.
    if exit_code == 2:
        reason = None
        if stdout_str:
            try:
                parsed = json.loads(stdout_str)
                reason = parsed.get("reason")
            except (json.JSONDecodeError, ValueError):
                pass
        if not reason and stderr_str:
            reason = stderr_str
        if not reason:
            reason = "blocked by hook (exit code 2)"
        raise RuntimeError(reason)

    if exit_code != 0:
        raise RuntimeError(f"hook exited with code {exit_code}: {stderr_str}")

    if not stdout_str:
        return None

    try:
        resp = json.loads(stdout_str)
    except (json.JSONDecodeError, ValueError) as e:
        raise RuntimeError(f"invalid JSON on hook stdout: {stdout_str}") from e

    should_continue = resp.get("continue")
    decision = resp.get("decision")
    if should_continue is False or decision == "block":
        reason = resp.get("reason", "blocked by hook")
        raise RuntimeError(reason)

    return resp
