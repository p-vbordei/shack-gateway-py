"""MCP gateway proxy: aggregates downstream servers, applies security pipeline."""

from __future__ import annotations

import asyncio
import json
import logging
from itertools import count
from typing import Any, Optional, Tuple

from .config import GatewayConfig
from .discovery import ToolCatalog, is_meta_tool, meta_tool_schemas
from .discovery import META_LIST_TOOLS, META_DESCRIBE_TOOL, META_CALL_TOOL, META_LIST_SERVERS
from .downstream import DownstreamClient
from .hooks import HookRunner
from .permissions import PermissionEngine, Allow, Deny, Prompt
from .redaction import Redactor
from .sandbox import WorkspaceSandbox

logger = logging.getLogger(__name__)

PROTOCOL_VERSION = "2024-11-05"
GATEWAY_NAME = "shack-gateway"
GATEWAY_VERSION = "0.1.0"


def _success(id_val: Any, result: Any) -> dict:
    return {"jsonrpc": "2.0", "result": result, "id": id_val}


def _error(id_val: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "error": {"code": code, "message": message}, "id": id_val}


def _text_result(value: Any) -> dict:
    """Wrap a value as an MCP tool-call result content block."""
    return {"content": [{"type": "text", "text": json.dumps(value)}]}


class McpGatewayProxy:
    def __init__(
        self,
        expose_mode: str,
        clients: dict[str, DownstreamClient],
        catalog: ToolCatalog,
        resources: list[Any],
        resource_owner: dict[str, str],
        sandbox: WorkspaceSandbox,
        permissions: PermissionEngine,
        hooks: HookRunner,
        redactor: Redactor,
    ) -> None:
        self._expose_mode = expose_mode
        self._clients = clients
        self._catalog = catalog
        self._resources = resources
        self._resource_owner = resource_owner
        self._sandbox = sandbox
        self._permissions = permissions
        self._hooks = hooks
        self._redactor = redactor
        self._seq = count()

    @classmethod
    async def init(cls, config: GatewayConfig) -> "McpGatewayProxy":
        sandbox = WorkspaceSandbox(config.workspace_root)
        permissions = PermissionEngine(config.permissions)
        hooks = HookRunner(config.pre_tool_hook, config.post_tool_hook)
        redactor = Redactor(config.redact_fields)
        timeout = float(max(1, config.request_timeout_secs))

        logger.info("registering %d downstream server(s)", len(config.servers))

        clients: dict[str, DownstreamClient] = {}
        failed: list[str] = []

        # Pass 1: spawn child processes.
        for name, srv_cfg in sorted(config.servers.items()):
            try:
                client = await DownstreamClient.spawn(name, srv_cfg, timeout)
                clients[name] = client
                logger.info("spawned downstream server '%s'", name)
            except Exception as e:
                logger.error("failed to spawn '%s': %s", name, e)
                failed.append(name)

        # Pass 2: initialize handshake.
        live: list[str] = []
        for name in sorted(clients.keys()):
            client = clients[name]
            init_params = {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": GATEWAY_NAME, "version": GATEWAY_VERSION},
            }
            try:
                await client.send_request("initialize", init_params, f"init-{name}")
                await client.notify("notifications/initialized", {})
                logger.info("handshake complete with '%s'", name)
                live.append(name)
            except Exception as e:
                logger.error("handshake with '%s' failed: %s", name, e)
                failed.append(name)
                del clients[name]

        # Pass 3: tool discovery.
        catalog = ToolCatalog()
        for name in live:
            client = clients[name]
            try:
                resp = await client.send_request("tools/list", {}, f"tools-{name}")
                result = resp.get("result", {})
                tools = result.get("tools", []) if isinstance(result, dict) else []
                for tool in tools:
                    ns = catalog.register(name, tool)
                    if ns:
                        logger.debug("registered tool '%s'", ns)
            except Exception as e:
                logger.warning("tool discovery failed for '%s': %s", name, e)
        logger.info("tool discovery complete: %d tool(s) registered", catalog.tool_count())

        # Pass 4: resource discovery (optional — many servers expose none).
        resources: list[Any] = []
        resource_owner: dict[str, str] = {}
        for name in live:
            client = clients[name]
            try:
                resp = await client.send_request("resources/list", {}, f"resources-{name}")
                result = resp.get("result", {})
                res_list = result.get("resources", []) if isinstance(result, dict) else []
                for res in res_list:
                    uri = res.get("uri")
                    if uri:
                        resource_owner[uri] = name
                        resources.append(res)
            except Exception as e:
                logger.debug("server '%s' listed no resources: %s", name, e)

        if failed:
            logger.warning(
                "gateway starting in DEGRADED mode: %d server(s) failed: %s",
                len(failed),
                ", ".join(failed),
            )
        else:
            logger.info(
                "gateway healthy: %d server(s) live, %d tool(s) available",
                len(live),
                catalog.tool_count(),
            )

        return cls(
            expose_mode=config.expose_mode,
            clients=clients,
            catalog=catalog,
            resources=resources,
            resource_owner=resource_owner,
            sandbox=sandbox,
            permissions=permissions,
            hooks=hooks,
            redactor=redactor,
        )

    async def handle_client_request(self, req: dict) -> Optional[dict]:
        id_val = req.get("id")
        method = req.get("method")

        if not method:
            if id_val is not None:
                return _error(id_val, -32600, "invalid request: missing method")
            return None

        # No id means a notification: act on it but never reply.
        if id_val is None:
            await self._forward_notification(method, req.get("params"))
            return None

        params = req.get("params") or {}

        if method == "initialize":
            return _success(id_val, self._initialize_result())
        elif method == "ping":
            return _success(id_val, {})
        elif method == "tools/list":
            return _success(id_val, self._tools_list_result())
        elif method == "tools/call":
            return await self._handle_tools_call(id_val, params)
        elif method == "resources/list":
            return _success(id_val, {"resources": self._resources})
        elif method == "resources/read":
            return await self._handle_resources_read(id_val, params)
        elif method == "prompts/list":
            return _success(id_val, {"prompts": []})
        else:
            return _error(id_val, -32601, f"method not found: {method}")

    def _initialize_result(self) -> dict:
        return {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}, "resources": {}},
            "serverInfo": {"name": GATEWAY_NAME, "version": GATEWAY_VERSION},
        }

    def _tools_list_result(self) -> dict:
        if self._expose_mode == "progressive":
            return {"tools": meta_tool_schemas()}
        return {"tools": self._catalog.full_tool_list()}

    async def _handle_tools_call(self, id_val: Any, params: Any) -> dict:
        name = params.get("name") if isinstance(params, dict) else None
        if not name:
            return _error(id_val, -32602, "invalid params: missing tool name")
        arguments = params.get("arguments") or {} if isinstance(params, dict) else {}

        if is_meta_tool(name):
            return await self._handle_meta_tool(id_val, name, arguments)

        result, err = await self._invoke_pipeline(name, arguments)
        if err is not None:
            return _error(id_val, err[0], err[1])
        return _success(id_val, result)

    async def _handle_meta_tool(self, id_val: Any, name: str, arguments: Any) -> dict:
        if name == META_LIST_TOOLS:
            query = arguments.get("query") if isinstance(arguments, dict) else None
            server = arguments.get("server") if isinstance(arguments, dict) else None
            tools = self._catalog.search(query, server)
            return _success(id_val, _text_result({"tools": tools, "count": len(tools)}))

        elif name == META_DESCRIBE_TOOL:
            tool_name = arguments.get("name") if isinstance(arguments, dict) else None
            entry = self._catalog.get(tool_name) if tool_name else None
            if not entry:
                label = tool_name or "(missing 'name')"
                return _error(id_val, -32602, f"unknown tool: {label}")
            return _success(
                id_val,
                _text_result(
                    {
                        "name": entry.namespaced_name,
                        "server": entry.server_name,
                        "description": entry.description,
                        "inputSchema": entry.input_schema,
                    }
                ),
            )

        elif name == META_LIST_SERVERS:
            return _success(
                id_val, _text_result({"servers": self._catalog.server_summaries()})
            )

        elif name == META_CALL_TOOL:
            tool_name = arguments.get("name") if isinstance(arguments, dict) else None
            if not tool_name:
                return _error(id_val, -32602, "missing 'name' for shack_call_tool")
            inner_args = arguments.get("arguments") or {} if isinstance(arguments, dict) else {}
            result, err = await self._invoke_pipeline(tool_name, inner_args)
            if err is not None:
                return _error(id_val, err[0], err[1])
            return _success(id_val, result)

        else:
            return _error(id_val, -32601, f"unknown gateway tool: {name}")

    async def _invoke_pipeline(
        self, namespaced: str, arguments: Any
    ) -> Tuple[Optional[Any], Optional[Tuple[int, str]]]:
        """
        Run the full security pipeline and return (result, None) or (None, (code, msg)).
        Pipeline: sandbox -> permissions -> pre-hook -> route -> post-hook.
        """
        entry = self._catalog.get(namespaced)
        if not entry:
            return None, (-32601, f"tool not found: {namespaced}")

        # Layer 1: workspace sandbox.
        try:
            self._sandbox.validate_tool_arguments(arguments)
        except ValueError as e:
            return None, (-32001, f"sandbox violation: {e}")

        args_str = json.dumps(arguments)

        # Layer 2: declarative permission policy.
        decision = self._permissions.evaluate(namespaced, args_str)
        if isinstance(decision, Deny):
            return None, (-32002, f"blocked by permission policy: {decision.reason}")
        elif isinstance(decision, Prompt):
            return None, (
                -32002,
                f"{decision.reason}; the gateway has no interactive prompter — add an allow rule",
            )

        # Layer 3: pre-tool hook (run in thread pool to avoid blocking the event loop).
        try:
            loop = asyncio.get_event_loop()
            override_decision, final_args_str = await loop.run_in_executor(
                None, self._hooks.run_pre_tool_use, namespaced, args_str
            )
        except RuntimeError as e:
            return None, (-32003, f"blocked by pre-tool hook: {e}")
        except Exception as e:
            return None, (-32603, f"pre-tool hook task failed: {e}")

        if override_decision == "deny":
            return None, (-32002, "denied by pre-tool hook permission decision")

        try:
            final_args = json.loads(final_args_str)
        except (json.JSONDecodeError, ValueError):
            final_args = arguments

        # Route to the owning downstream server.
        client = self._clients.get(entry.server_name)
        if not client:
            return None, (-32603, f"server '{entry.server_name}' is unavailable")

        req_id = self._next_id()
        logger.info("routing '%s' -> server '%s'", namespaced, entry.server_name)
        logger.debug("call arguments (redacted): %s", self._redactor.redact(final_args))

        downstream_params = {"name": entry.original_name, "arguments": final_args}
        try:
            response = await client.send_request("tools/call", downstream_params, req_id)
        except Exception as e:
            return None, (-32603, f"downstream error: {e}")

        if "error" in response:
            err = response["error"]
            code = err.get("code", -32603) if isinstance(err, dict) else -32603
            message = (
                err.get("message", "downstream server error")
                if isinstance(err, dict)
                else "downstream server error"
            )
            return None, (code, message)

        result = response.get("result") or {}
        result_is_error = bool(result.get("isError")) if isinstance(result, dict) else False

        # Layer 4: post-tool hook.
        try:
            loop = asyncio.get_event_loop()
            await loop.run_in_executor(
                None,
                self._hooks.run_post_tool_use,
                namespaced,
                args_str,
                result,
                result_is_error,
            )
        except RuntimeError as e:
            return None, (-32003, f"result rejected by post-tool hook: {e}")
        except Exception as e:
            return None, (-32603, f"post-tool hook task failed: {e}")

        return result, None

    async def _handle_resources_read(self, id_val: Any, params: Any) -> dict:
        uri = params.get("uri") if isinstance(params, dict) else None
        if not uri:
            return _error(id_val, -32602, "invalid params: missing 'uri'")
        owner = self._resource_owner.get(uri)
        if not owner:
            return _error(id_val, -32602, f"unknown resource: {uri}")
        client = self._clients.get(owner)
        if not client:
            return _error(id_val, -32603, "resource server is unavailable")
        req_id = self._next_id()
        try:
            response = await client.send_request("resources/read", {"uri": uri}, req_id)
        except Exception as e:
            return _error(id_val, -32603, f"downstream error: {e}")
        if "error" in response:
            err = response["error"]
            code = err.get("code", -32603) if isinstance(err, dict) else -32603
            message = (
                err.get("message", "downstream server error")
                if isinstance(err, dict)
                else "downstream server error"
            )
            return _error(id_val, code, message)
        return _success(id_val, response.get("result") or {})

    async def _forward_notification(self, method: str, params: Any) -> None:
        # The client's initialized notification is consumed here; downstream
        # servers were already initialized during startup.
        if method == "notifications/initialized":
            return
        p = params or {}
        for client in self._clients.values():
            await client.notify(method, p)

    def _next_id(self) -> str:
        return f"shack-{next(self._seq)}"
