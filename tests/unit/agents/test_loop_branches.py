"""Branch coverage for loop.py: timeout, executor cost cap, malformed URL
 in domain check, action-window eviction, and error-counter reset on success."""
from __future__ import annotations

import pytest
from dualai.agents.executor import Executor
from dualai.agents.loop import _domain_allowed, _domain_of, run_loop
from dualai.agents.planner import Planner
from dualai.browser.fake_browser import FakeBrowser, FakePage
from dualai.llm.fake_client import FakeLLMClient, Scripted
from dualai.observability.cost import CostCapExceeded, CostTracker, ModelPricing
from dualai.schemas.observation import Interactable
from dualai.schemas.planner import PlannerDecision
from dualai.schemas.task import Constraints, Task


def _page_with_button() -> FakePage:
    return FakePage(
        url="https://github.com/o/r",
        title="R",
        interactables=[Interactable(index=0, role="button", name="Submit")],
    )


def test_domain_of_handles_malformed_url_without_crashing():
    assert _domain_of("not a url") == ""
    assert _domain_of("https://github.com/x") == "github.com"


def test_domain_allowed_matches_subdomains():
    assert _domain_allowed("https://api.github.com/x", {"github.com"})
    assert not _domain_allowed("https://evil.com", {"github.com"})


@pytest.mark.asyncio
async def test_loop_aborts_on_timeout(monkeypatch):
    """Patch time.monotonic so the elapsed check trips before step 0."""
    from dualai.agents import loop as loop_mod

    t = {"v": 0.0}

    def fake_monotonic() -> float:
        # first call (start) returns 0, subsequent calls return way past timeout
        t["v"] += 1000.0
        return t["v"]

    monkeypatch.setattr(loop_mod.time, "monotonic", fake_monotonic)

    fb = FakeBrowser(initial_page=_page_with_button())
    result = await run_loop(
        task=Task(
            goal="x",
            constraints=Constraints(
                max_steps=5, max_cost_usd=1.0, timeout_sec=1
            ),
        ),
        browser=fb,
        planner=Planner(llm=FakeLLMClient([])),
        executor=Executor(llm=FakeLLMClient([])),
        domain_allowlist={"github.com"},
    )
    assert result.status == "aborted"
    assert result.reason == "timeout"


@pytest.mark.asyncio
async def test_loop_executor_cost_cap_aborts():
    """Cost cap that only trips on the executor's add() call, not the planner's."""
    fb = FakeBrowser(initial_page=_page_with_button())
    planner_llm = FakeLLMClient(
        [
            Scripted(
                PlannerDecision,
                {"thought": "x", "next_goal": "y", "done": False},
            )
        ],
        model="cheap",
    )
    executor_llm = FakeLLMClient(
        [
            Scripted(
                Executor.SCHEMA,
                {"action_payload": {"action": "noop", "reason": "r"}},
            )
        ],
        model="expensive",
    )
    tracker = CostTracker(
        cap_usd=0.001,
        pricing={
            "cheap": ModelPricing(input_per_mtok=0.0, output_per_mtok=0.0),
            "expensive": ModelPricing(
                input_per_mtok=1_000_000, output_per_mtok=1_000_000
            ),
        },
    )
    result = await run_loop(
        task=Task(goal="x"),
        browser=fb,
        planner=Planner(llm=planner_llm),
        executor=Executor(llm=executor_llm),
        domain_allowlist={"github.com"},
        cost_tracker=tracker,
    )
    assert result.status == "aborted"
    assert result.reason == "cost_cap"
    # planner add kept tracker at 0.0; executor add pushed it past the cap
    assert result.cost_usd > 0
    with pytest.raises(CostCapExceeded):
        # confirm the tracker itself is now poisoned
        tracker.add(model="expensive", input_tokens=1, output_tokens=0)


@pytest.mark.asyncio
async def test_loop_error_counter_resets_after_success():
    """Two failing clicks on a bad index, then a successful click — should
    NOT hit error_loop (cap=3) because the success resets the counter."""
    page = FakePage(
        url="https://github.com",
        title="GH",
        interactables=[Interactable(index=0, role="button", name="Submit")],
    )
    fb = FakeBrowser(initial_page=page)

    planner_llm = FakeLLMClient(
        [
            Scripted(
                PlannerDecision,
                {"thought": f"s{i}", "next_goal": "x", "done": False},
            )
            for i in range(3)
        ]
        + [
            Scripted(
                PlannerDecision,
                {
                    "thought": "done",
                    "done": True,
                    "result": {"issue_url": "https://github.com/o/r/issues/9"},
                },
            )
        ]
    )
    executor_llm = FakeLLMClient(
        [
            # 2 bad-index clicks (errors), then good index 0 (success resets), noop, done handled by planner
            Scripted(
                Executor.SCHEMA,
                {"action_payload": {"action": "click", "index": 99}},
            ),
            Scripted(
                Executor.SCHEMA,
                {"action_payload": {"action": "click", "index": 99}},
            ),
            Scripted(
                Executor.SCHEMA,
                {"action_payload": {"action": "click", "index": 0}},
            ),
        ]
    )
    result = await run_loop(
        task=Task(
            goal="x",
            constraints=Constraints(
                max_steps=10, max_cost_usd=10, timeout_sec=60
            ),
        ),
        browser=fb,
        planner=Planner(llm=planner_llm),
        executor=Executor(llm=executor_llm),
        domain_allowlist={"github.com"},
        consecutive_errors_cap=3,
        same_action_repeat=5,
    )
    assert result.status == "done"
    assert result.steps == 3


@pytest.mark.asyncio
async def test_loop_action_window_evicts_old_signatures():
    """Three different actions in a row must NOT trigger action_loop
    (all distinct), proving the window tracks unique actions, not count."""
    page = FakePage(
        url="https://github.com",
        title="GH",
        interactables=[
            Interactable(index=0, role="button", name="a"),
            Interactable(index=1, role="button", name="b"),
            Interactable(index=2, role="button", name="c"),
            Interactable(index=3, role="button", name="d"),
        ],
    )
    fb = FakeBrowser(initial_page=page)

    planner_llm = FakeLLMClient(
        [
            Scripted(
                PlannerDecision,
                {"thought": f"t{i}", "next_goal": "x", "done": False},
            )
            for i in range(4)
        ]
        + [
            Scripted(
                PlannerDecision,
                {
                    "thought": "done",
                    "done": True,
                    "result": {"issue_url": "https://github.com/o/r/issues/1"},
                },
            )
        ]
    )
    # 4 distinct click indices exercises window pop(0) at step 3
    executor_llm = FakeLLMClient(
        [
            Scripted(
                Executor.SCHEMA,
                {"action_payload": {"action": "click", "index": i}},
            )
            for i in range(4)
        ]
    )
    result = await run_loop(
        task=Task(goal="x"),
        browser=fb,
        planner=Planner(llm=planner_llm),
        executor=Executor(llm=executor_llm),
        domain_allowlist={"github.com"},
        same_action_repeat=3,
    )
    assert result.status == "done"
