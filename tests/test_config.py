"""Tests for config parsing and defaults."""

import json
import tempfile
import os
import pytest
from shack_gateway.config import GatewayConfig, DEFAULT_REDACT_FIELDS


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
