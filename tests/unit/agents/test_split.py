import asyncio

import pytest

from dualai.agents.executor import Executor
from dualai.agents.planner import Planner
from dualai.agents.split import run_executor_loop, run_planner_loop
from dualai.browser.fake_browser import FakeBrowser, FakePage
from dualai.llm.fake_client import FakeLLMClient, Scripted
from dualai.observability.control import ControlClient, ControlServer
from dualai.schemas.observation import Interactable
from dualai.schemas.planner import PlannerDecision
from dualai.schemas.task import Constraints, Task


def _page() -> FakePage:
    return FakePage(
        url="https://github.com/o/r/issues/new",
        title="New Issue",
        interactables=[Interactable(index=0, role="button", name="Submit")],
        extractables={0: {"href": "https://github.com/o/r/issues/1"}},
    )


async def _connected_pair() -> tuple[ControlServer, ControlClient]:
    server = ControlServer()
    port = await server.start()
    client = ControlClient()
    await client.connect(port=port)
    await server.wait_for_planner(timeout=1.0)
    return server, client


def _planner_with_done() -> Planner:
    return Planner(
        llm=FakeLLMClient(
            [
                Scripted(
                    schema=PlannerDecision,
                    payload={
                        "thought": "click",
                        "next_goal": "click submit",
                        "done": False,
                    },
                ),
                Scripted(
                    schema=PlannerDecision,
                    payload={
                        "thought": "done",
                        "done": True,
                        "result": {
                            "issue_url": "https://github.com/o/r/issues/1"
                        },
                    },
                ),
            ]
        )
    )


def _executor_with_click() -> Executor:
    return Executor(
        llm=FakeLLMClient(
            [
                Scripted(
                    schema=Executor.SCHEMA,
                    payload={
                        "action_payload": {"action": "click", "index": 0}
                    },
                )
            ]
        )
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_split_run_reaches_done():
    server, client = await _connected_pair()
    dest = FakePage(
        url="https://github.com/o/r/issues/1",
        title="Issue 1",
        interactables=[],
    )

    def tool_host_factory(_url):
        return FakeBrowser(
            initial_page=_page(), transitions={("click", 0): dest}
        )

    task = Task(goal="open issue", start_url="https://example.com")
    planner = _planner_with_done()
    executor = _executor_with_click()

    exec_task = asyncio.create_task(
        run_executor_loop(
            executor=executor,
            server=server,
            tool_host_factory=tool_host_factory,
        )
    )
    try:
        result = await asyncio.wait_for(
            run_planner_loop(task=task, planner=planner, client=client),
            timeout=2.0,
        )
        await asyncio.wait_for(exec_task, timeout=1.0)
    finally:
        await client.close()
        await server.stop()
    assert result.status == "done"
    assert result.result is not None
    assert result.result.issue_url.endswith("/issues/1")
    assert result.steps >= 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_split_aborts_on_max_steps():
    server, client = await _connected_pair()

    def tool_host_factory(_url):
        return FakeBrowser(initial_page=_page())

    planner = Planner(
        llm=FakeLLMClient(
            [
                Scripted(
                    schema=PlannerDecision,
                    payload={
                        "thought": "loop",
                        "next_goal": "click submit",
                        "done": False,
                    },
                )
                for _ in range(10)
            ]
        )
    )
    executor = Executor(
        llm=FakeLLMClient(
            [
                Scripted(
                    schema=Executor.SCHEMA,
                    payload={
                        "action_payload": {
                            "action": "noop",
                            "reason": "re-observe",
                        }
                    },
                )
                for _ in range(10)
            ]
        )
    )

    task = Task(
        goal="x",
        start_url="https://example.com",
        constraints=Constraints(
            max_steps=2, max_cost_usd=10, timeout_sec=60
        ),
    )
    exec_task = asyncio.create_task(
        run_executor_loop(
            executor=executor,
            server=server,
            tool_host_factory=tool_host_factory,
        )
    )
    try:
        result = await asyncio.wait_for(
            run_planner_loop(task=task, planner=planner, client=client),
            timeout=2.0,
        )
        await asyncio.wait_for(exec_task, timeout=1.0)
    finally:
        await client.close()
        await server.stop()
    assert result.status == "aborted"
    assert result.reason == "max_steps"


class _CapturingBroadcaster:
    """Minimal stand-in for EventBroadcaster — captures published events
    so the executor's local perspective can be asserted in tests."""

    def __init__(self) -> None:
        self.events: list[dict] = []

    async def publish(self, event: dict) -> None:
        self.events.append(event)

    async def start(self, **_: object) -> None:
        return None

    async def stop(self) -> None:  # pragma: no cover - parity stub
        return None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_split_executor_publishes_local_events():
    server, client = await _connected_pair()
    dest = FakePage(
        url="https://github.com/o/r/issues/1",
        title="Issue 1",
        interactables=[],
    )

    def tool_host_factory(_url):
        return FakeBrowser(
            initial_page=_page(), transitions={("click", 0): dest}
        )

    task = Task(goal="open issue", start_url="https://example.com")
    planner = _planner_with_done()
    executor = _executor_with_click()
    sink = _CapturingBroadcaster()

    exec_task = asyncio.create_task(
        run_executor_loop(
            executor=executor,
            server=server,
            tool_host_factory=tool_host_factory,
            broadcaster=sink,
        )
    )
    try:
        await asyncio.wait_for(
            run_planner_loop(task=task, planner=planner, client=client),
            timeout=2.0,
        )
        await asyncio.wait_for(exec_task, timeout=1.0)
    finally:
        await client.close()
        await server.stop()

    types = [e["type"] for e in sink.events]
    assert "executor_recv_start" in types
    assert "executor_recv_goal" in types
    assert "executor" in types
    assert "action_result" in types
    assert "executor_recv_end" in types

    recv_goal = next(e for e in sink.events if e["type"] == "executor_recv_goal")
    assert recv_goal["next_goal"] == "click submit"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_split_executor_publishes_fault_event():
    server, client = await _connected_pair()

    def tool_host_factory(_url):
        return FakeBrowser(initial_page=_page())

    planner = Planner(
        llm=FakeLLMClient(
            [
                Scripted(
                    schema=PlannerDecision,
                    payload={
                        "thought": "click",
                        "next_goal": "click submit",
                        "done": False,
                    },
                )
            ]
        )
    )

    class _BoomExecutor(Executor):
        def __init__(self) -> None:
            super().__init__(llm=FakeLLMClient([]))

        async def act(self, *, next_goal, observation):
            raise RuntimeError("backend exploded")

    task = Task(goal="x", start_url="https://example.com")
    sink = _CapturingBroadcaster()
    exec_task = asyncio.create_task(
        run_executor_loop(
            executor=_BoomExecutor(),
            server=server,
            tool_host_factory=tool_host_factory,
            broadcaster=sink,
        )
    )
    try:
        await asyncio.wait_for(
            run_planner_loop(task=task, planner=planner, client=client),
            timeout=2.0,
        )
        await asyncio.wait_for(exec_task, timeout=1.0)
    finally:
        await client.close()
        await server.stop()

    fault = next(
        (e for e in sink.events if e["type"] == "executor_fault"), None
    )
    assert fault is not None
    assert fault["error"] == "backend exploded"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_split_aborts_on_executor_fault():
    server, client = await _connected_pair()

    def tool_host_factory(_url):
        return FakeBrowser(initial_page=_page())

    planner = Planner(
        llm=FakeLLMClient(
            [
                Scripted(
                    schema=PlannerDecision,
                    payload={
                        "thought": "click",
                        "next_goal": "click submit",
                        "done": False,
                    },
                )
            ]
        )
    )

    class _BoomExecutor(Executor):
        def __init__(self) -> None:
            super().__init__(llm=FakeLLMClient([]))

        async def act(self, *, next_goal, observation):
            raise RuntimeError("backend exploded")

    executor = _BoomExecutor()
    task = Task(goal="x", start_url="https://example.com")
    exec_task = asyncio.create_task(
        run_executor_loop(
            executor=executor,
            server=server,
            tool_host_factory=tool_host_factory,
        )
    )
    try:
        result = await asyncio.wait_for(
            run_planner_loop(task=task, planner=planner, client=client),
            timeout=2.0,
        )
        await asyncio.wait_for(exec_task, timeout=1.0)
    finally:
        await client.close()
        await server.stop()
    assert result.status == "aborted"
    assert result.reason == "executor_fault"
