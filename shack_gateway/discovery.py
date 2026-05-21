"""Tool catalog and progressive-discovery meta-tool definitions.

The catalog is the authoritative index of every downstream tool the gateway
knows about. Tools are keyed by their *namespaced* name (``server__tool``) to
avoid collisions when two downstream servers expose identically-named tools.

Progressive discovery works by exposing only the four ``shack_*`` meta-tools
to the client by default. The client calls :data:`META_LIST_TOOLS` or
:data:`META_DESCRIBE_TOOL` to explore the catalog without loading all schemas
at once, then uses :data:`META_CALL_TOOL` to invoke a specific tool through
the full security pipeline.
"""

from __future__ import annotations

from typing import Any, Optional

NS_SEP = "__"
META_PREFIX = "shack_"

META_LIST_TOOLS = "shack_list_tools"
META_DESCRIBE_TOOL = "shack_describe_tool"
META_CALL_TOOL = "shack_call_tool"
META_LIST_SERVERS = "shack_list_servers"


def is_meta_tool(name: str) -> bool:
    """Return True if ``name`` refers to a gateway meta-tool (``shack_*``)."""
    return name.startswith(META_PREFIX)


def _summarize(description: str) -> str:
    """Condense a description to a one-line summary, capped at ~140 chars."""
    trimmed = description.strip()
    if not trimmed:
        return "(no description provided)"
    # Take first sentence or paragraph.
    for sep in (".", "\n"):
        idx = trimmed.find(sep)
        if idx != -1:
            first = trimmed[:idx].strip()
            if first:
                trimmed = first
                break
    if len(trimmed) > 140:
        return trimmed[:137] + "..."
    return trimmed


class CatalogEntry:
    __slots__ = (
        "namespaced_name",
        "server_name",
        "original_name",
        "summary",
        "description",
        "input_schema",
    )

    def __init__(
        self,
        namespaced_name: str,
        server_name: str,
        original_name: str,
        description: str,
        input_schema: Any,
    ) -> None:
        self.namespaced_name = namespaced_name
        self.server_name = server_name
        self.original_name = original_name
        self.description = description
        self.summary = _summarize(description)
        self.input_schema = input_schema


class ToolCatalog:
    """Aggregated catalog of all downstream tools, keyed by namespaced name."""

    def __init__(self) -> None:
        # BTreeMap equivalent: use a regular dict, keep insertion order, sort on output.
        self._entries: dict[str, CatalogEntry] = {}

    def register(self, server_name: str, tool: dict) -> Optional[str]:
        """Register a downstream tool in the catalog.

        :param server_name: The server that owns this tool.
        :param tool: Raw tool object from the downstream ``tools/list`` response.
        :returns: The namespaced name (``server__tool``) on success, or ``None``
            if the tool object had no usable ``name`` field.
        """
        original_name = tool.get("name")
        if not original_name:
            return None
        namespaced_name = f"{server_name}{NS_SEP}{original_name}"
        description = tool.get("description", "")
        input_schema = tool.get("inputSchema", {"type": "object"})
        entry = CatalogEntry(
            namespaced_name=namespaced_name,
            server_name=server_name,
            original_name=original_name,
            description=description,
            input_schema=input_schema,
        )
        self._entries[namespaced_name] = entry
        return namespaced_name

    def get(self, namespaced_name: str) -> Optional[CatalogEntry]:
        return self._entries.get(namespaced_name)

    def tool_count(self) -> int:
        return len(self._entries)

    def names(self) -> list[str]:
        return sorted(self._entries.keys())

    def full_tool_list(self) -> list[dict]:
        return [
            {
                "name": e.namespaced_name,
                "description": e.description,
                "inputSchema": e.input_schema,
            }
            for e in sorted(self._entries.values(), key=lambda e: e.namespaced_name)
        ]

    def search(self, query: Optional[str], server: Optional[str]) -> list[dict]:
        q = query.lower() if query else None
        results = []
        for e in sorted(self._entries.values(), key=lambda e: e.namespaced_name):
            if server is not None and e.server_name != server:
                continue
            if q is not None:
                haystack = (
                    e.namespaced_name.lower()
                    + " "
                    + e.summary.lower()
                    + " "
                    + e.description.lower()
                )
                if q not in haystack:
                    continue
            results.append(
                {
                    "name": e.namespaced_name,
                    "server": e.server_name,
                    "summary": e.summary,
                }
            )
        return results

    def server_summaries(self) -> list[dict]:
        by_server: dict[str, list[str]] = {}
        for e in sorted(self._entries.values(), key=lambda e: e.namespaced_name):
            by_server.setdefault(e.server_name, []).append(e.namespaced_name)
        return [
            {
                "server": server,
                "tool_count": len(tools),
                "tools": tools,
            }
            for server, tools in sorted(by_server.items())
        ]


def meta_tool_schemas() -> list[dict]:
    """Schemas for the four gateway meta-tools exposed in progressive mode."""
    return [
        {
            "name": META_LIST_TOOLS,
            "description": (
                "List downstream tools available through the gateway as compact "
                "{name, server, summary} entries. Optionally filter by server or a keyword. "
                "Returns no input schemas — call shack_describe_tool for a tool's full schema."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Case-insensitive keyword filter."},
                    "server": {
                        "type": "string",
                        "description": "Restrict results to one downstream server.",
                    },
                },
            },
        },
        {
            "name": META_DESCRIBE_TOOL,
            "description": (
                "Return the full description and JSON input schema for one downstream "
                "tool, identified by its namespaced name (server__tool)."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "Namespaced tool name, e.g. filesystem__read_file.",
                    }
                },
                "required": ["name"],
            },
        },
        {
            "name": META_CALL_TOOL,
            "description": (
                "Invoke a downstream tool by its namespaced name. The call passes "
                "through the gateway's sandbox, permission, and hook pipeline before routing."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "Namespaced tool name (server__tool).",
                    },
                    "arguments": {
                        "type": "object",
                        "description": "Arguments forwarded to the downstream tool.",
                    },
                },
                "required": ["name"],
            },
        },
        {
            "name": META_LIST_SERVERS,
            "description": "List the connected downstream servers with their tool counts.",
            "inputSchema": {"type": "object", "properties": {}},
        },
    ]
