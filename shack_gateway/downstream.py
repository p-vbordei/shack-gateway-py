"""Downstream MCP server client: spawns and multiplexes over stdio."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any, Optional

from .config import ServerConfig

logger = logging.getLogger(__name__)


def _id_to_str(id_val: Any) -> str:
    """Normalize a JSON-RPC id to a string key for the pending map."""
    if isinstance(id_val, str):
        return id_val
    return str(id_val)


class DownstreamClient:
    def __init__(
        self,
        name: str,
        proc: asyncio.subprocess.Process,
        timeout: float,
    ) -> None:
        self.name = name
        self._proc = proc
        self._timeout = timeout
        self._alive = True
        self._pending: dict[str, asyncio.Future] = {}
        self._stdin_lock = asyncio.Lock()
        self._reader_task: Optional[asyncio.Task] = None
        self._stderr_task: Optional[asyncio.Task] = None

    @classmethod
    async def spawn(
        cls, name: str, config: ServerConfig, timeout: float
    ) -> "DownstreamClient":
        env = {**os.environ, **config.env}
        proc = await asyncio.create_subprocess_exec(
            config.command,
            *config.args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )
        client = cls(name=name, proc=proc, timeout=timeout)
        client._reader_task = asyncio.create_task(client._stdout_reader())
        client._stderr_task = asyncio.create_task(client._stderr_forwarder())
        return client

    async def _stdout_reader(self) -> None:
        assert self._proc.stdout is not None
        try:
            async for raw_line in self._proc.stdout:
                line = raw_line.decode(errors="replace").rstrip("\n")
                if not line:
                    continue
                logger.debug("[%s stdout] %s", self.name, line)
                try:
                    msg = json.loads(line)
                except (json.JSONDecodeError, ValueError):
                    continue
                msg_id = msg.get("id")
                if msg_id is not None:
                    key = _id_to_str(msg_id)
                    fut = self._pending.pop(key, None)
                    if fut and not fut.done():
                        fut.set_result(msg)
        finally:
            self._alive = False
            logger.warning("downstream server '%s' closed its output stream", self.name)
            # Fail any still-pending requests quickly.
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(
                        RuntimeError(f"downstream server '{self.name}' closed before responding")
                    )
            self._pending.clear()

    async def _stderr_forwarder(self) -> None:
        assert self._proc.stderr is not None
        async for raw_line in self._proc.stderr:
            line = raw_line.decode(errors="replace").rstrip("\n")
            logger.warning("[%s stderr] %s", self.name, line)

    def is_alive(self) -> bool:
        return self._alive

    async def send_request(self, method: str, params: Any, req_id: str) -> Any:
        if not self._alive:
            raise RuntimeError(f"downstream server '{self.name}' is not available")

        loop = asyncio.get_event_loop()
        fut: asyncio.Future = loop.create_future()
        self._pending[req_id] = fut

        request = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params,
            "id": req_id,
        }
        try:
            await self._write_line(request)
        except Exception:
            self._pending.pop(req_id, None)
            raise

        try:
            return await asyncio.wait_for(asyncio.shield(fut), timeout=self._timeout)
        except asyncio.TimeoutError:
            self._pending.pop(req_id, None)
            raise RuntimeError(
                f"downstream server '{self.name}' timed out after {self._timeout}s"
            )

    async def notify(self, method: str, params: Any) -> None:
        notif = {"jsonrpc": "2.0", "method": method, "params": params}
        try:
            await self._write_line(notif)
        except Exception as e:
            logger.warning("failed to send notification to '%s': %s", self.name, e)

    async def _write_line(self, message: Any) -> None:
        assert self._proc.stdin is not None
        payload = json.dumps(message) + "\n"
        async with self._stdin_lock:
            self._proc.stdin.write(payload.encode())
            await self._proc.stdin.drain()
