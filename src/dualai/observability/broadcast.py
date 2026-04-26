"""TCP loopback broadcaster for live planner/executor observation.

A single `dualai run` publishes JSON-lines events to every connected
`dualai watch` terminal. Subscribers come and go freely; the publisher
never blocks or crashes on subscriber disconnects.

`TeeBroadcaster` wraps any other broadcaster (or none) and additionally
calls a local sink for every event — used by `dualai run` to render
events inline on the user's own terminal without requiring them to
launch `dualai watch` separately.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import sys
from collections.abc import Callable
from typing import Any


class EventBroadcaster:
    def __init__(self) -> None:
        self._server: asyncio.Server | None = None
        self._subs: set[asyncio.StreamWriter] = set()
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
        self._subs.add(writer)
        try:
            await reader.read()        # block until EOF = client disconnect
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        finally:
            self._subs.discard(writer)
            with contextlib.suppress(Exception):
                writer.close()
                await writer.wait_closed()

    async def publish(self, event: dict[str, Any]) -> None:
        if not self._subs:
            return
        line = (json.dumps(event, ensure_ascii=False) + "\n").encode()
        dead: list[asyncio.StreamWriter] = []
        for w in self._subs:
            try:
                w.write(line)
                await w.drain()
            except (ConnectionResetError, BrokenPipeError, OSError):
                dead.append(w)
        for w in dead:
            self._subs.discard(w)

    async def stop(self) -> None:
        for w in list(self._subs):
            with contextlib.suppress(Exception):
                w.close()
        self._subs.clear()
        if self._server:
            self._server.close()
            with contextlib.suppress(Exception):
                await self._server.wait_closed()


class TeeBroadcaster:
    """Forwards every event to ``inner`` (any object with an async
    ``publish``) AND calls ``sink(event)`` synchronously. Used by
    ``dualai run`` to render events on the user's own terminal in
    addition to (optionally) broadcasting over TCP to ``dualai watch``.
    """

    def __init__(
        self,
        *,
        inner: EventBroadcaster | None = None,
        sink: Callable[[dict[str, Any]], None],
    ) -> None:
        self._inner = inner
        self._sink = sink

    async def publish(self, event: dict[str, Any]) -> None:
        try:
            self._sink(event)
        except Exception as e:  # noqa: BLE001
            print(f"[render error] {e}", file=sys.stderr)
        if self._inner is not None:
            await self._inner.publish(event)

    async def start(self, **kwargs: Any) -> int | None:
        if self._inner is not None:
            return await self._inner.start(**kwargs)
        return None

    async def stop(self) -> None:
        if self._inner is not None:
            await self._inner.stop()
