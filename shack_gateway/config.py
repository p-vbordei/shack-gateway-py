"""Gateway configuration loading and defaults.

This module defines the data classes that hold all gateway settings and the
:meth:`GatewayConfig.load_from_file` classmethod that reads them from a JSON
file. All fields except ``workspace_root`` are optional and fall back to safe
defaults when omitted.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Optional


DEFAULT_REDACT_FIELDS = [
    "password",
    "passwd",
    "secret",
    "token",
    "access_token",
    "refresh_token",
    "api_key",
    "apikey",
    "authorization",
    "auth",
    "cookie",
    "private_key",
    "privatekey",
    "client_secret",
    "session_token",
    "credential",
    "credentials",
]


@dataclass
class ServerConfig:
    """Configuration for a single downstream MCP server process.

    The gateway spawns ``command`` with ``args`` at startup, merging ``env``
    on top of its own environment. The child process communicates with the
    gateway over stdio using the MCP JSON-RPC protocol.
    """

    command: str
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: dict) -> "ServerConfig":
        """Build a :class:`ServerConfig` from a raw config dictionary."""
        return cls(
            command=d["command"],
            args=d.get("args", []),
            env=d.get("env", {}),
        )


@dataclass
class PermissionConfig:
    """Declarative allow/deny rule set with a default fallback decision.

    ``deny`` rules are evaluated before ``allow`` rules and always win.
    When no rule matches, ``default_decision`` applies. ``"prompt"`` is
    surfaced as an error because the gateway cannot prompt interactively —
    add an explicit allow rule instead.
    """

    default_decision: str = "allow"  # "allow" | "deny" | "prompt"
    allow: list[str] = field(default_factory=list)
    deny: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict) -> "PermissionConfig":
        """Build a :class:`PermissionConfig` from a raw config dictionary."""
        return cls(
            default_decision=d.get("default_decision", "allow"),
            allow=d.get("allow", []),
            deny=d.get("deny", []),
        )


@dataclass
class GatewayConfig:
    """Top-level gateway configuration.

    Loaded from a JSON file via :meth:`load_from_file`. Every field except
    ``workspace_root`` is optional; omitted fields revert to their documented
    defaults.
    """

    workspace_root: str
    expose_mode: str = "progressive"  # "progressive" | "full"
    pre_tool_hook: Optional[str] = None
    post_tool_hook: Optional[str] = None
    permissions: PermissionConfig = field(default_factory=PermissionConfig)
    redact_fields: list[str] = field(default_factory=lambda: list(DEFAULT_REDACT_FIELDS))
    request_timeout_secs: int = 30
    servers: dict[str, ServerConfig] = field(default_factory=dict)

    @classmethod
    def load_from_file(cls, path: str) -> "GatewayConfig":
        """Read and parse a gateway configuration file.

        :param path: Filesystem path to a JSON config file.
        :raises RuntimeError: If the file cannot be read or contains invalid JSON.
        """
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except OSError as e:
            raise RuntimeError(f"failed to read config '{path}': {e}") from e
        except json.JSONDecodeError as e:
            raise RuntimeError(f"failed to parse config '{path}': {e}") from e

        servers = {
            name: ServerConfig.from_dict(srv)
            for name, srv in data.get("servers", {}).items()
        }
        perms_data = data.get("permissions", {})
        permissions = PermissionConfig.from_dict(perms_data) if perms_data else PermissionConfig()

        redact_fields = data.get("redact_fields", list(DEFAULT_REDACT_FIELDS))
        timeout = max(1, int(data.get("request_timeout_secs", 30)))

        return cls(
            workspace_root=data["workspace_root"],
            expose_mode=data.get("expose_mode", "progressive"),
            pre_tool_hook=data.get("pre_tool_hook"),
            post_tool_hook=data.get("post_tool_hook"),
            permissions=permissions,
            redact_fields=redact_fields,
            request_timeout_secs=timeout,
            servers=servers,
        )
