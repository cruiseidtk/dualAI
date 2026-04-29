import asyncio

import pytest

from dualai.agents.executor import Executor
from dualai.agents.planner import Planner
from dualai.agents.split import run_executor_loop, run_planner_loop
from dualai.browser.fake_browser import FakeBrowser, FakePage
from dualai.llm.fake_client import FakeLLMClient, Scripted
from dualai.observability.control import ControlClient, ControlServer
from dualai.schemas.control import End, NextGoal, Start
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
                        "result": {"issue_url": "https://github.com/o/r/issues/1"},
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
                    payload={"action_payload": {"action": "click", "index": 0}},
                )
            ]
        )
    )


class _Collector:
    def __init__(self) -> None:
        self.events = []

    async def publish(self, event):
        self.events.append(event)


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
        return FakeBrowser(initial_page=_page(), transitions={("click", 0): dest})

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
async def test_executor_loop_publishes_action_progress():
    server, client = await _connected_pair()
    dest = FakePage(
        url="https://github.com/o/r/issues/1",
        title="Issue 1",
        interactables=[],
    )
    collector = _Collector()

    def tool_host_factory(_url):
        return FakeBrowser(initial_page=_page(), transitions={("click", 0): dest})

    exec_task = asyncio.create_task(
        run_executor_loop(
            executor=_executor_with_click(),
            server=server,
            tool_host_factory=tool_host_factory,
            broadcaster=collector,
        )
    )
    try:
        await client.send(Start(goal="open issue", start_url="https://example.com"))
        initial = await asyncio.wait_for(client.recv(), timeout=1.0)
        assert initial.step == 0

        await client.send(NextGoal(step=0, next_goal="click submit"))
        report = await asyncio.wait_for(client.recv(), timeout=1.0)
        await client.send(End(status="done"))
        await asyncio.wait_for(exec_task, timeout=1.0)
    finally:
        await client.close()
        await server.stop()

    assert report.step == 1
    assert [event["type"] for event in collector.events] == [
        "executor_recv_start",
        "executor_recv_goal",
        "executor",
        "action_result",
        "executor_recv_end",
    ]
    assert collector.events[1]["next_goal"] == "click submit"
    assert collector.events[2]["action"] == {"action": "click", "index": 0}
    assert collector.events[3]["ok"] is True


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
        constraints=Constraints(max_steps=2, max_cost_usd=10, timeout_sec=60),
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
