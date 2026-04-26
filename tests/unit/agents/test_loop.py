import pytest
from dualai.agents.executor import Executor
from dualai.agents.loop import run_loop
from dualai.agents.planner import Planner
from dualai.browser.fake_browser import FakeBrowser, FakePage
from dualai.llm.fake_client import FakeLLMClient, Scripted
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


@pytest.mark.asyncio
async def test_loop_reaches_done():
    dest = FakePage(
        url="https://github.com/o/r/issues/1", title="Issue 1", interactables=[]
    )
    fb = FakeBrowser(initial_page=_page(), transitions={("click", 0): dest})
    planner_llm = FakeLLMClient(
        [
            Scripted(
                schema=PlannerDecision,
                payload={
                    "thought": "click submit",
                    "next_goal": "click the submit button",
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
    executor_llm = FakeLLMClient(
        [
            Scripted(
                schema=Executor.SCHEMA,
                payload={"action_payload": {"action": "click", "index": 0}},
            ),
        ]
    )
    result = await run_loop(
        task=Task(goal="open issue", start_url="https://example.com"),
        browser=fb,
        planner=Planner(llm=planner_llm),
        executor=Executor(llm=executor_llm),
    )
    assert result.status == "done"
    assert result.result.issue_url.endswith("/issues/1")
    assert result.steps >= 1


@pytest.mark.asyncio
async def test_loop_aborts_on_max_steps():
    fb = FakeBrowser(initial_page=_page())
    planner_llm = FakeLLMClient(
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
    executor_llm = FakeLLMClient(
        [
            Scripted(
                schema=Executor.SCHEMA,
                payload={
                    "action_payload": {"action": "noop", "reason": "re-observe"}
                },
            )
            for _ in range(10)
        ]
    )
    result = await run_loop(
        task=Task(
            goal="x",
            start_url="https://example.com",
            constraints=Constraints(max_steps=2, max_cost_usd=10, timeout_sec=60),
        ),
        browser=fb,
        planner=Planner(llm=planner_llm),
        executor=Executor(llm=executor_llm),
    )
    assert result.status == "aborted"
    assert result.reason == "max_steps"


@pytest.mark.asyncio
async def test_loop_aborts_on_same_failed_action_repeat():
    """Action-loop abort fires when the SAME action fails N times in a row.
    Repeated *successful* identical actions are allowed — see the
    re-checking-bash idiom."""
    fb = FakeBrowser(initial_page=_page())
    planner_llm = FakeLLMClient(
        [
            Scripted(
                schema=PlannerDecision,
                payload={"thought": "loop", "next_goal": "click", "done": False},
            )
            for _ in range(5)
        ]
    )
    # index=999 is out of range → click fails every time
    executor_llm = FakeLLMClient(
        [
            Scripted(
                schema=Executor.SCHEMA,
                payload={"action_payload": {"action": "click", "index": 999}},
            )
            for _ in range(5)
        ]
    )
    result = await run_loop(
        task=Task(goal="x", start_url="https://example.com"),
        browser=fb,
        planner=Planner(llm=planner_llm),
        executor=Executor(llm=executor_llm),
        same_action_repeat=3,
        consecutive_errors_cap=99,  # disable error_loop to isolate action_loop
    )
    assert result.status == "aborted"
    assert result.reason == "action_loop"


@pytest.mark.asyncio
async def test_loop_does_not_abort_on_repeated_successful_actions():
    """Three identical *successful* actions must NOT trip action_loop."""
    fb = FakeBrowser(initial_page=_page())
    planner_llm = FakeLLMClient(
        [
            Scripted(
                schema=PlannerDecision,
                payload={
                    "thought": "step",
                    "next_goal": "click",
                    "done": False,
                },
            )
            for _ in range(3)
        ]
        + [
            Scripted(
                schema=PlannerDecision,
                payload={
                    "thought": "done",
                    "done": True,
                    "result": {
                        "issue_url": "https://github.com/o/r/issues/1"
                    },
                },
            )
        ]
    )
    executor_llm = FakeLLMClient(
        [
            Scripted(
                schema=Executor.SCHEMA,
                payload={"action_payload": {"action": "click", "index": 0}},
            )
            for _ in range(3)
        ]
    )
    result = await run_loop(
        task=Task(goal="x", start_url="https://example.com"),
        browser=fb,
        planner=Planner(llm=planner_llm),
        executor=Executor(llm=executor_llm),
        same_action_repeat=3,
    )
    assert result.status == "done"
