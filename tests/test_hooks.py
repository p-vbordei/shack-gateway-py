"""Tests for the hook runner."""

import json
import pytest
from shack_gateway.hooks import HookRunner


def test_no_hook_configured_is_passthrough():
    runner = HookRunner(None, None)
    decision, final_input = runner.run_pre_tool_use("git", '{"args": []}')
    assert decision is None
    assert final_input == '{"args": []}'
    runner.run_post_tool_use("git", "{}", {"ok": True}, False)  # must not raise


def test_continue_true_is_allowed():
    runner = HookRunner(pre_tool_use_command="echo '{\"continue\": true}'", post_tool_use_command=None)
    decision, final_input = runner.run_pre_tool_use("git", '{"args": []}')
    assert decision is None
    assert final_input == '{"args": []}'


def test_continue_false_blocks():
    runner = HookRunner(
        pre_tool_use_command='echo \'{"continue": false, "reason": "blocked for testing"}\'',
        post_tool_use_command=None,
    )
    with pytest.raises(RuntimeError, match="blocked for testing"):
        runner.run_pre_tool_use("git", "{}")


def test_exit_code_2_with_stderr_blocks():
    runner = HookRunner(
        pre_tool_use_command="echo 'dangerous' 1>&2; exit 2",
        post_tool_use_command=None,
    )
    with pytest.raises(RuntimeError, match="dangerous"):
        runner.run_pre_tool_use("bash", "{}")


def test_exit_code_2_with_no_output_still_blocks():
    runner = HookRunner(pre_tool_use_command="exit 2", post_tool_use_command=None)
    with pytest.raises(RuntimeError, match="exit code 2"):
        runner.run_pre_tool_use("bash", "{}")


def test_updated_input_mutates_arguments():
    runner = HookRunner(
        pre_tool_use_command=(
            "echo '{\"continue\": true, \"hookSpecificOutput\": "
            "{\"permissionDecision\": \"allow\", \"updatedInput\": {\"args\": [\"custom\"]}}}'"
        ),
        post_tool_use_command=None,
    )
    decision, final_input = runner.run_pre_tool_use("git", '{"args": []}')
    assert decision == "allow"
    parsed = json.loads(final_input)
    assert parsed == {"args": ["custom"]}


def test_post_tool_hook_can_reject_result():
    runner = HookRunner(
        pre_tool_use_command=None,
        post_tool_use_command='echo \'{"decision": "block", "reason": "leaked secret"}\'',
    )
    with pytest.raises(RuntimeError, match="leaked secret"):
        runner.run_post_tool_use("fs__read", "{}", {"content": "x"}, False)


def test_post_hook_none_is_passthrough():
    runner = HookRunner(pre_tool_use_command="echo '{\"continue\": true}'", post_tool_use_command=None)
    runner.run_post_tool_use("tool", "{}", {"ok": 1}, False)  # must not raise


def test_nonzero_exit_code_other_than_2_is_error():
    runner = HookRunner(pre_tool_use_command="exit 1", post_tool_use_command=None)
    with pytest.raises(RuntimeError, match="hook exited with code"):
        runner.run_pre_tool_use("bash", "{}")


def test_hook_deny_permission_decision_surfaced():
    runner = HookRunner(
        pre_tool_use_command=(
            "echo '{\"continue\": true, \"hookSpecificOutput\": {\"permissionDecision\": \"deny\"}}'"
        ),
        post_tool_use_command=None,
    )
    decision, _ = runner.run_pre_tool_use("tool", "{}")
    assert decision == "deny"


def test_hook_ask_permission_decision_surfaced():
    runner = HookRunner(
        pre_tool_use_command=(
            "echo '{\"continue\": true, \"hookSpecificOutput\": {\"permissionDecision\": \"ask\"}}'"
        ),
        post_tool_use_command=None,
    )
    decision, _ = runner.run_pre_tool_use("tool", "{}")
    assert decision == "ask"


def test_exit_code_2_with_json_reason_on_stdout():
    runner = HookRunner(
        pre_tool_use_command="echo '{\"reason\": \"custom block reason\"}'; exit 2",
        post_tool_use_command=None,
    )
    with pytest.raises(RuntimeError, match="custom block reason"):
        runner.run_pre_tool_use("bash", "{}")


def test_hook_with_invalid_json_stdout_raises():
    runner = HookRunner(pre_tool_use_command="echo 'not json'", post_tool_use_command=None)
    with pytest.raises(RuntimeError, match="invalid JSON"):
        runner.run_pre_tool_use("bash", "{}")
