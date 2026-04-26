"""TCP loopback transport for the planner↔executor control channel.

Single-connection, JSON-line framed, bidirectional. Distinct from
`broadcast.py`, which is a one-way fan-out used by `dualai watch`.

Layout:

    executor process                    planner process
    ┌──────────────────┐  port file  ┌────────────────────┐
    │ ControlServer    │◀────────────│ ControlClient      │
    │  start() listens │             │  connect() reads   │
    │  accept() blocks │             │   var/dualai.port  │
    │  send / recv     │◀───────────▶│  send / recv       │
    └──────────────────┘             └────────────────────┘

Either side may close cleanly; the other surfaces ``ChannelClosed``.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
from typing import Any

from pydantic import TypeAdapter, ValidationError

from dualai.schemas.control import ExecutorMessage, PlannerMessage

_PLANNER_ADAPTER: TypeAdapter[PlannerMessage] = TypeAdapter(PlannerMessage)
_EXECUTOR_ADAPTER: TypeAdapter[ExecutorMessage] = TypeAdapter(ExecutorMessage)


class ChannelClosed(RuntimeError):
    """Raised by ``recv`` when the peer hung up cleanly."""


class _Endpoint:
    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        *,
        recv_adapter: TypeAdapter[Any],
    ) -> None:
        self._reader = reader
        self._writer = writer
        self._recv_adapter = recv_adapter

    async def send(self, msg: Any) -> None:
        if hasattr(msg, "model_dump"):
            payload = msg.model_dump(mode="json")
        else:
            payload = msg
        line = (json.dumps(payload, ensure_ascii=False) + "\n").encode()
        try:
            self._writer.write(line)
            await self._writer.drain()
        except (ConnectionResetError, BrokenPipeError, OSError) as e:
            raise ChannelClosed(str(e)) from e

    async def recv(self) -> Any:
        try:
            raw = await self._reader.readline()
        except (ConnectionResetError, asyncio.IncompleteReadError) as e:
            raise ChannelClosed(str(e)) from e
        if not raw:
            raise ChannelClosed("peer closed connection")
        try:
            obj = json.loads(raw.decode())
        except json.JSONDecodeError as e:
            raise ChannelClosed(f"malformed frame: {e}") from e
        try:
            return self._recv_adapter.validate_python(obj)
        except ValidationError as e:
            raise ChannelClosed(f"invalid message: {e}") from e

    async def close(self) -> None:
        with contextlib.suppress(Exception):
            self._writer.close()
            await self._writer.wait_closed()


class ControlServer:
    """Executor side. Listens for a single planner connection."""

    def __init__(self) -> None:
        self._server: asyncio.Server | None = None
        self._endpoint: _Endpoint | None = None
        self._connected = asyncio.Event()
        self.port: int = 0

    async def start(self, *, host: str = "127.0.0.1", port: int = 0) -> int:
        self._server = await asyncio.start_server(
            self._on_connect, host=host, port=port
        )
        sock = self._server.sockets[0]
        self.port = sock.getsockname()[1]
        return self.port

    async def _on_connect(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        if self._endpoint is not None:
            # Already paired — refuse extra clients.
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()
            return
        self._endpoint = _Endpoint(
            reader, writer, recv_adapter=_PLANNER_ADAPTER
        )
        self._connected.set()

    async def wait_for_planner(self, *, timeout: float | None = None) -> None:
        if timeout is None:
            await self._connected.wait()
        else:
            await asyncio.wait_for(self._connected.wait(), timeout=timeout)

    async def send(self, msg: Any) -> None:
        if self._endpoint is None:
            raise ChannelClosed("planner not connected")
        await self._endpoint.send(msg)

    async def recv(self) -> PlannerMessage:
        if self._endpoint is None:
            raise ChannelClosed("planner not connected")
        return await self._endpoint.recv()

    async def stop(self) -> None:
        if self._endpoint is not None:
            await self._endpoint.close()
            self._endpoint = None
        if self._server is not None:
            self._server.close()
            with contextlib.suppress(Exception):
                await self._server.wait_closed()
            self._server = None


class ControlClient:
    """Planner side. Dials a single executor."""

    def __init__(self) -> None:
        self._endpoint: _Endpoint | None = None

    async def connect(self, *, host: str = "127.0.0.1", port: int) -> None:
        reader, writer = await asyncio.open_connection(host, port)
        self._endpoint = _Endpoint(
            reader, writer, recv_adapter=_EXECUTOR_ADAPTER
        )

    async def send(self, msg: Any) -> None:
        if self._endpoint is None:
            raise ChannelClosed("not connected")
        await self._endpoint.send(msg)

    async def recv(self) -> ExecutorMessage:
        if self._endpoint is None:
            raise ChannelClosed("not connected")
        return await self._endpoint.recv()

    async def close(self) -> None:
        if self._endpoint is not None:
            await self._endpoint.close()
            self._endpoint = None
