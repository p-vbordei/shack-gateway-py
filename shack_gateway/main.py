"""Async main loop: reads JSON-RPC from stdin, writes responses to stdout."""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from argparse import ArgumentParser

from .config import GatewayConfig
from .proxy import McpGatewayProxy

# All log output goes to stderr so it cannot corrupt the JSON-RPC stream on stdout.
logging.basicConfig(
    stream=sys.stderr,
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger(__name__)

_stdout_lock = asyncio.Lock()


async def _write_message(message: dict) -> None:
    line = json.dumps(message) + "\n"
    async with _stdout_lock:
        sys.stdout.write(line)
        sys.stdout.flush()


async def _run(config_path: str) -> None:
    logger.info("loading gateway configuration from '%s'", config_path)
    try:
        config = GatewayConfig.load_from_file(config_path)
    except RuntimeError as e:
        logger.error("%s", e)
        sys.exit(1)

    try:
        gateway = await McpGatewayProxy.init(config)
    except Exception as e:
        logger.error("gateway initialization failed: %s", e)
        sys.exit(1)

    logger.info("shack-gateway is ready; serving client requests on stdio")

    loop = asyncio.get_event_loop()
    reader = asyncio.StreamReader()
    protocol = asyncio.StreamReaderProtocol(reader)
    await loop.connect_read_pipe(lambda: protocol, sys.stdin)

    tasks: set[asyncio.Task] = set()

    async def handle_line(line: str) -> None:
        line = line.strip()
        if not line:
            return
        try:
            req = json.loads(line)
        except (json.JSONDecodeError, ValueError) as e:
            await _write_message(
                {
                    "jsonrpc": "2.0",
                    "error": {"code": -32700, "message": f"parse error: {e}"},
                    "id": None,
                }
            )
            return
        response = await gateway.handle_client_request(req)
        if response is not None:
            await _write_message(response)

    try:
        while True:
            try:
                raw = await reader.readline()
            except Exception:
                break
            if not raw:
                break
            line = raw.decode(errors="replace")
            # Each request runs as an independent task so slow downstream calls
            # never block unrelated requests.
            task = asyncio.create_task(handle_line(line))
            tasks.add(task)
            task.add_done_callback(tasks.discard)
    finally:
        # Drain in-flight tasks before shutdown.
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    logger.info("shack-gateway shut down cleanly")


def main() -> None:
    parser = ArgumentParser(
        description="shack-gateway: progressive-discovery, security-hardened MCP aggregator"
    )
    parser.add_argument(
        "--config",
        default="shack-config.json",
        help="Path to the gateway configuration file.",
    )
    args = parser.parse_args()
    asyncio.run(_run(args.config))


if __name__ == "__main__":
    main()
