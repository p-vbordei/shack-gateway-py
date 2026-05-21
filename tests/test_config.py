"""Tests for config parsing and defaults."""

import json
import tempfile
import os
import pytest
from shack_gateway.config import GatewayConfig, DEFAULT_REDACT_FIELDS, ServerConfig, PermissionConfig


def test_defaults_apply_for_minimal_config():
    cfg = GatewayConfig(**{"workspace_root": "/tmp"})
    assert cfg.expose_mode == "progressive"
    assert cfg.permissions.default_decision == "allow"
    assert cfg.request_timeout_secs == 30
    assert cfg.redact_fields


def test_load_from_file_minimal():
    data = {"workspace_root": "/tmp"}
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(data, f)
        path = f.name
    try:
        cfg = GatewayConfig.load_from_file(path)
        assert cfg.workspace_root == "/tmp"
        assert cfg.expose_mode == "progressive"
        assert cfg.request_timeout_secs == 30
        assert cfg.servers == {}
    finally:
        os.unlink(path)


def test_load_from_file_explicit_fields():
    data = {
        "workspace_root": "/tmp",
        "expose_mode": "full",
        "permissions": {"default_decision": "deny", "deny": ["a__b(*)"]},
        "request_timeout_secs": 5,
    }
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(data, f)
        path = f.name
    try:
        cfg = GatewayConfig.load_from_file(path)
        assert cfg.expose_mode == "full"
        assert cfg.permissions.default_decision == "deny"
        assert len(cfg.permissions.deny) == 1
        assert cfg.request_timeout_secs == 5
    finally:
        os.unlink(path)


def test_load_from_file_missing_raises():
    with pytest.raises(RuntimeError, match="failed to read config"):
        GatewayConfig.load_from_file("/nonexistent/path/config.json")


def test_load_from_file_invalid_json_raises():
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        f.write("not json")
        path = f.name
    try:
        with pytest.raises(RuntimeError, match="failed to parse config"):
            GatewayConfig.load_from_file(path)
    finally:
        os.unlink(path)


def test_server_config_from_dict_full():
    d = {"command": "node", "args": ["dist/index.js", "--readonly"], "env": {"KEY": "val"}}
    srv = ServerConfig.from_dict(d)
    assert srv.command == "node"
    assert srv.args == ["dist/index.js", "--readonly"]
    assert srv.env == {"KEY": "val"}


def test_server_config_from_dict_minimal():
    srv = ServerConfig.from_dict({"command": "my_server"})
    assert srv.args == []
    assert srv.env == {}


def test_permission_config_from_dict_defaults():
    cfg = PermissionConfig.from_dict({})
    assert cfg.default_decision == "allow"
    assert cfg.allow == []
    assert cfg.deny == []


def test_permission_config_from_dict_explicit():
    cfg = PermissionConfig.from_dict({
        "default_decision": "prompt",
        "allow": ["fs__read(*)"],
        "deny": ["fs__write(rm -rf:*)"],
    })
    assert cfg.default_decision == "prompt"
    assert len(cfg.allow) == 1
    assert len(cfg.deny) == 1


def test_load_from_file_with_servers():
    data = {
        "workspace_root": "/tmp",
        "servers": {
            "fs": {"command": "node", "args": ["index.js"]}
        },
    }
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(data, f)
        path = f.name
    try:
        cfg = GatewayConfig.load_from_file(path)
        assert "fs" in cfg.servers
        assert cfg.servers["fs"].command == "node"
    finally:
        os.unlink(path)


def test_load_from_file_custom_redact_fields():
    data = {"workspace_root": "/tmp", "redact_fields": ["my_secret", "custom_key"]}
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(data, f)
        path = f.name
    try:
        cfg = GatewayConfig.load_from_file(path)
        assert cfg.redact_fields == ["my_secret", "custom_key"]
    finally:
        os.unlink(path)


def test_load_from_file_hooks_parse():
    data = {
        "workspace_root": "/tmp",
        "pre_tool_hook": "echo pre",
        "post_tool_hook": "echo post",
    }
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(data, f)
        path = f.name
    try:
        cfg = GatewayConfig.load_from_file(path)
        assert cfg.pre_tool_hook == "echo pre"
        assert cfg.post_tool_hook == "echo post"
    finally:
        os.unlink(path)


def test_request_timeout_minimum_is_one():
    # Values of 0 or negative should be clamped to 1.
    data = {"workspace_root": "/tmp", "request_timeout_secs": 0}
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(data, f)
        path = f.name
    try:
        cfg = GatewayConfig.load_from_file(path)
        assert cfg.request_timeout_secs >= 1
    finally:
        os.unlink(path)


def test_default_redact_fields_contain_common_names():
    # Ensure the built-in list covers obvious credential field names.
    for name in ("password", "token", "secret", "api_key", "authorization"):
        assert name in DEFAULT_REDACT_FIELDS, f"missing expected field: {name}"
