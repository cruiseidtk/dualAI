from __future__ import annotations

import asyncio
import json

import pytest
from dualai.observability.broadcast import EventBroadcaster


@pytest.mark.asyncio
async def test_publish_with_no_subscribers_is_noop():
    b = EventBroadcaster()
    await b.start()
    try:
        # Should not raise / block even with no subs.
        await b.publish({"type": "planner", "step": 0})
    finally:
        await b.stop()


@pytest.mark.asyncio
async def test_single_subscriber_receives_events():
    b = EventBroadcaster()
    port = await b.start()
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        # Give the server a tick to register the connection.
        await asyncio.sleep(0.05)
        await b.publish({"type": "planner", "step": 0, "thought": "hi"})
        await b.publish({"type": "done", "step": 1})

        line1 = json.loads((await reader.readline()).decode())
        line2 = json.loads((await reader.readline()).decode())
        assert line1 == {"type": "planner", "step": 0, "thought": "hi"}
        assert line2 == {"type": "done", "step": 1}
        writer.close()
        await writer.wait_closed()
    finally:
        await b.stop()


@pytest.mark.asyncio
async def test_two_subscribers_both_receive_all_events():
    b = EventBroadcaster()
    port = await b.start()
    try:
        r1, w1 = await asyncio.open_connection("127.0.0.1", port)
        r2, w2 = await asyncio.open_connection("127.0.0.1", port)
        await asyncio.sleep(0.05)
        await b.publish({"type": "planner", "step": 0})

        a = json.loads((await r1.readline()).decode())
        c = json.loads((await r2.readline()).decode())
        assert a == c == {"type": "planner", "step": 0}
        for w in (w1, w2):
            w.close()
            await w.wait_closed()
    finally:
        await b.stop()


@pytest.mark.asyncio
async def test_subscriber_disconnect_does_not_crash_publisher():
    b = EventBroadcaster()
    port = await b.start()
    try:
        _, w = await asyncio.open_connection("127.0.0.1", port)
        await asyncio.sleep(0.05)
        w.close()
        await w.wait_closed()
        await asyncio.sleep(0.05)   # let server notice disconnect
        # Should not raise even though the subscriber is gone.
        await b.publish({"type": "planner", "step": 0})
    finally:
        await b.stop()
