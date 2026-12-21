from __future__ import annotations

import asyncio
import logging
import os
import sys
from time import monotonic, time
from urllib.parse import urlsplit

import websockets
from dotenv import load_dotenv
from websockets.exceptions import ConnectionClosed, InvalidHandshake

from .bridge_status import HEARTBEAT_SECONDS, PONG_TIMEOUT_SECONDS, Snapshot, ToolSync

load_dotenv()

LOGGER = logging.getLogger("stackchan.xiaozhi_mcp")
INITIAL_BACKOFF_SECONDS = 1
MAX_BACKOFF_SECONDS = 60


def validate_endpoint(endpoint: str) -> str:
    parsed = urlsplit(endpoint)
    if parsed.scheme not in {"ws", "wss"} or not parsed.netloc:
        raise ValueError("XIAOZHI_MCP_ENDPOINT must be a valid ws:// or wss:// URL")
    if not parsed.query:
        raise ValueError("XIAOZHI_MCP_ENDPOINT is missing its token query string")
    return parsed.hostname or "unknown-host"


async def _pipe_websocket_to_stdio(websocket, process: asyncio.subprocess.Process, sync: ToolSync) -> None:
    assert process.stdin is not None
    async for message in websocket:
        if isinstance(message, bytes):
            message = message.decode("utf-8")
        sync.incoming(message)
        process.stdin.write(message.rstrip("\n").encode("utf-8") + b"\n")
        await process.stdin.drain()


async def _pipe_stdio_to_websocket(process: asyncio.subprocess.Process, websocket, sync: ToolSync) -> None:
    assert process.stdout is not None
    while line := await process.stdout.readline():
        message = line.decode("utf-8").rstrip("\n")
        await websocket.send(message)
        sync.forwarded(message)


async def _pipe_stderr(process: asyncio.subprocess.Process) -> None:
    assert process.stderr is not None
    while line := await process.stderr.readline():
        text = line.decode("utf-8", errors="replace").rstrip()
        if "Processing request of type PingRequest" in text:
            continue
        LOGGER.info("MCP server: %s", text)


async def _heartbeat(websocket, snapshot: Snapshot) -> None:
    while True:
        pong = await websocket.ping()
        await asyncio.wait_for(pong, timeout=PONG_TIMEOUT_SECONDS)
        snapshot.last_pong_at = time()
        snapshot.publish()
        await asyncio.sleep(HEARTBEAT_SECONDS)


async def connect_once(endpoint: str, snapshot: Snapshot) -> None:
    host = validate_endpoint(endpoint)
    LOGGER.info("Connecting to XiaoZhi MCP host %s", host)
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "stackchan_gateway.mcp_tools",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env={**os.environ, "STACKCHAN_MCP_SHARED_TIMERS": "1"},
    )
    try:
        async with websockets.connect(endpoint, ping_interval=None, open_timeout=10, close_timeout=5) as websocket:
            LOGGER.info("Connected; advertising configured StackChan tools")
            snapshot.state = "connected"
            snapshot.publish()
            sync = ToolSync(snapshot)
            tasks = [
                asyncio.create_task(_pipe_websocket_to_stdio(websocket, process, sync)),
                asyncio.create_task(_pipe_stdio_to_websocket(process, websocket, sync)),
                asyncio.create_task(_pipe_stderr(process)),
                asyncio.create_task(_heartbeat(websocket, snapshot)),
            ]
            try:
                done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    task.result()
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
    finally:
        if process.returncode is None:
            process.terminate()
            try:
                await asyncio.wait_for(process.wait(), timeout=5)
            except TimeoutError:
                process.kill()
                await process.wait()


async def run_forever(endpoint: str) -> None:
    backoff = INITIAL_BACKOFF_SECONDS
    try:
        while True:
            snapshot = Snapshot(state="connecting")
            snapshot.publish()
            started = monotonic()
            try:
                await connect_once(endpoint, snapshot)
                reason = "disconnected"
            except InvalidHandshake:
                reason = "rejected"
            except TimeoutError:
                reason = "timeout"
            except OSError:
                reason = "network"
            except ConnectionClosed:
                reason = "disconnected"
            except Exception as exc:
                LOGGER.debug("Bridge error type: %s", type(exc).__name__)
                reason = "bridge_error"
            if snapshot.last_pong_at and monotonic() - started >= 45:
                backoff = INITIAL_BACKOFF_SECONDS
            Snapshot(state="retrying", retry_at=time() + backoff, reason=reason).publish()
            LOGGER.warning("MCP connection ended (%s); retrying in %ss", reason, backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, MAX_BACKOFF_SECONDS)
    finally:
        Snapshot(state="stopped").publish()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    endpoint = os.getenv("XIAOZHI_MCP_ENDPOINT", "").strip()
    if not endpoint:
        raise SystemExit(
            "XIAOZHI_MCP_ENDPOINT is not configured. Copy it from StackChan World > Settings > MCP."
        )
    try:
        asyncio.run(run_forever(endpoint))
    except KeyboardInterrupt:
        LOGGER.info("Stopped")


if __name__ == "__main__":
    main()
