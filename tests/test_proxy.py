"""Tests for JSON-RPC response helpers and proxy logic."""

import json
import asyncio
import tempfile
import os
import subprocess
import sys
import pytest

from shack_gateway.proxy import _success, _error, _text_result, McpGatewayProxy
from shack_gateway.config import GatewayConfig


def test_success_response_preserves_id_type():
    resp = _success(7, {"ok": True})
    assert resp["id"] == 7
    assert resp["jsonrpc"] == "2.0"
    assert resp["result"]["ok"] is True

    resp2 = _success("abc", {})
    assert resp2["id"] == "abc"


def test_error_response_shape():
    resp = _error(1, -32601, "method not found: foo")
    assert resp["error"]["code"] == -32601
    assert resp["error"]["message"] == "method not found: foo"
    assert resp["id"] == 1


def test_text_result_wraps_content():
    result = _text_result({"count": 3})
    text = result["content"][0]["text"]
    parsed = json.loads(text)
    assert parsed["count"] == 3


def _write_temp_config():
    workspace = tempfile.gettempdir()
    data = {
        "workspace_root": workspace,
        "expose_mode": "progressive",
        "servers": {},
    }
    fd, path = tempfile.mkstemp(suffix=".json")
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    return path


def _run_gateway(config_path: str, requests: list) -> list:
    """Spawn the gateway process and return parsed JSON responses."""
    input_data = "\n".join(json.dumps(r) for r in requests) + "\n"
    result = subprocess.run(
        [sys.executable, "-m", "shack_gateway", "--config", config_path],
        input=input_data.encode(),
        capture_output=True,
        timeout=15,
    )
    assert result.returncode == 0, f"Gateway exited non-zero: {result.returncode}\n{result.stderr.decode()}"
    stdout = result.stdout.decode()
    responses = []
    for line in stdout.splitlines():
        line = line.strip()
        if line:
            responses.append(json.loads(line))
    return responses


def _find_by_id(responses: list, id_val) -> dict:
    for r in responses:
        if r.get("id") == id_val:
            return r
    raise AssertionError(f"No response found for id={id_val}")


def test_initialize_returns_protocol_version_and_server_info():
    config = _write_temp_config()
    try:
        responses = _run_gateway(config, [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "0.0.1"},
                },
            }
        ])
        resp = _find_by_id(responses, 1)
        assert "error" not in resp
        assert resp["result"]["protocolVersion"] is not None
        assert resp["result"]["serverInfo"]["name"] == "shack-gateway"
    finally:
        os.unlink(config)


def test_tools_list_returns_four_shack_meta_tools():
    config = _write_temp_config()
    try:
        responses = _run_gateway(config, [
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
        ])
        resp = _find_by_id(responses, 2)
        assert "error" not in resp
        tools = resp["result"]["tools"]
        assert len(tools) == 4
        names = {t["name"] for t in tools}
        for expected in ("shack_list_tools", "shack_describe_tool", "shack_call_tool", "shack_list_servers"):
            assert expected in names
    finally:
        os.unlink(config)


def test_tools_call_shack_list_servers_succeeds():
    config = _write_temp_config()
    try:
        responses = _run_gateway(config, [
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "shack_list_servers", "arguments": {}},
            }
        ])
        resp = _find_by_id(responses, 3)
        assert "error" not in resp
        content = resp["result"]["content"]
        assert len(content) > 0
        parsed = json.loads(content[0]["text"])
        assert "servers" in parsed
    finally:
        os.unlink(config)


def test_unknown_method_returns_method_not_found():
    config = _write_temp_config()
    try:
        responses = _run_gateway(config, [
            {"jsonrpc": "2.0", "id": 4, "method": "completely/unknown", "params": {}}
        ])
        resp = _find_by_id(responses, 4)
        assert resp["error"]["code"] == -32601
    finally:
        os.unlink(config)
