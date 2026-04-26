import asyncio

import pytest

from dualai.observability.control import (
    ChannelClosed,
    ControlClient,
    ControlServer,
)
from dualai.schemas.control import (
    End,
    ExecutorFault,
    NextGoal,
    Start,
    StepReport,
)
from dualai.schemas.observation import Observation


def _obs(step: int = 0) -> Observation:
    return Observation(step=step, url="https://example.com", title="ok")


async def _pair() -> tuple[ControlServer, ControlClient]:
    server = ControlServer()
    port = await server.start()
    client = ControlClient()
    await client.connect(port=port)
    await server.wait_for_planner(timeout=1.0)
    return server, client


@pytest.mark.unit
@pytest.mark.asyncio
async def test_round_trip_planner_to_executor():
    server, client = await _pair()
    try:
        await client.send(Start(goal="hi", start_url="https://example.com"))
        msg = await server.recv()
        assert isinstance(msg, Start)
        assert msg.goal == "hi"
    finally:
        await client.close()
        await server.stop()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_round_trip_executor_to_planner():
    server, client = await _pair()
    try:
        await server.send(StepReport(step=0, observation=_obs()))
        msg = await client.recv()
        assert isinstance(msg, StepReport)
        assert msg.step == 0
    finally:
        await client.close()
        await server.stop()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_full_dialogue():
    server, client = await _pair()
    try:
        # planner kicks off
        await client.send(Start(goal="x", start_url="https://example.com"))
        assert isinstance(await server.recv(), Start)
        # executor reports initial obs
        await server.send(StepReport(step=0, observation=_obs()))
        assert isinstance(await client.recv(), StepReport)
        # planner asks for next step
        await client.send(NextGoal(step=0, next_goal="click submit"))
        assert isinstance(await server.recv(), NextGoal)
        # executor faults
        await server.send(ExecutorFault(step=1, error="boom"))
        fault = await client.recv()
        assert isinstance(fault, ExecutorFault) and fault.error == "boom"
        # planner ends
        await client.send(End(status="aborted", reason="error_loop"))
        assert isinstance(await server.recv(), End)
    finally:
        await client.close()
        await server.stop()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_recv_raises_when_peer_closes():
    server, client = await _pair()
    try:
        await client.close()
        with pytest.raises(ChannelClosed):
            await asyncio.wait_for(server.recv(), timeout=1.0)
    finally:
        await server.stop()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_send_before_connect_raises():
    server = ControlServer()
    with pytest.raises(ChannelClosed):
        await server.send(StepReport(step=0, observation=_obs()))
    client = ControlClient()
    with pytest.raises(ChannelClosed):
        await client.send(End(status="aborted", reason="x"))


@pytest.mark.unit
@pytest.mark.asyncio
async def test_second_client_is_rejected():
    server = ControlServer()
    port = await server.start()
    first = ControlClient()
    await first.connect(port=port)
    await server.wait_for_planner(timeout=1.0)
    # Second connection: server closes immediately, recv raises.
    second = ControlClient()
    await second.connect(port=port)
    with pytest.raises(ChannelClosed):
        await asyncio.wait_for(second.recv(), timeout=1.0)
    await first.close()
    await second.close()
    await server.stop()
