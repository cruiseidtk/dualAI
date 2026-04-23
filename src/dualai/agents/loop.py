from __future__ import annotations

import time
from urllib.parse import urlparse

from dualai.agents.executor import Executor
from dualai.agents.planner import Planner
from dualai.browser.driver import BrowserDriver
from dualai.observability.cost import CostCapExceeded, CostTracker, ModelPricing
from dualai.schemas.action import Action, Goto
from dualai.schemas.result import RunResult
from dualai.schemas.task import Task

DEFAULT_PRICING: dict[str, ModelPricing] = {
    "claude-haiku-4-5-20251001": ModelPricing(
        input_per_mtok=1.0, output_per_mtok=5.0
    ),
    "claude-sonnet-4-6": ModelPricing(
        input_per_mtok=3.0, output_per_mtok=15.0
    ),
    "fake": ModelPricing(input_per_mtok=0.0, output_per_mtok=0.0),
}


def _action_signature(a: Action) -> tuple:
    d = a.model_dump()
    return tuple(sorted((k, str(v)) for k, v in d.items()))


def _domain_of(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower()
    except Exception:
        return ""


def _domain_allowed(url: str, allowlist: set[str]) -> bool:
    host = _domain_of(url)
    return any(host == d or host.endswith("." + d) for d in allowlist)


async def run_loop(
    *,
    task: Task,
    browser: BrowserDriver,
    planner: Planner,
    executor: Executor,
    domain_allowlist: set[str],
    consecutive_errors_cap: int = 3,
    same_action_repeat: int = 3,
    cost_tracker: CostTracker | None = None,
) -> RunResult:
    tracker = cost_tracker or CostTracker(
        cap_usd=task.constraints.max_cost_usd, pricing=DEFAULT_PRICING
    )
    await browser.start()
    try:
        return await _drive(
            task=task,
            browser=browser,
            planner=planner,
            executor=executor,
            domain_allowlist=domain_allowlist,
            consecutive_errors_cap=consecutive_errors_cap,
            same_action_repeat=same_action_repeat,
            tracker=tracker,
        )
    finally:
        await browser.close()


async def _drive(
    *,
    task: Task,
    browser: BrowserDriver,
    planner: Planner,
    executor: Executor,
    domain_allowlist: set[str],
    consecutive_errors_cap: int,
    same_action_repeat: int,
    tracker: CostTracker,
) -> RunResult:
    start = time.monotonic()
    step = 0
    observation = await browser.observe(step=step)
    recent_actions: list[tuple] = []
    consecutive_errors = 0

    def _aborted(reason: str) -> RunResult:
        return RunResult(
            status="aborted",
            reason=reason,
            steps=step,
            cost_usd=tracker.total_usd,
            final_observation=observation,
        )

    while True:
        if time.monotonic() - start > task.constraints.timeout_sec:
            return _aborted("timeout")

        try:
            decision, usage = await planner.decide(
                goal=task.goal, observation=observation
            )
            tracker.add(
                model=usage.model,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
            )
        except CostCapExceeded:
            return _aborted("cost_cap")

        if decision.done:
            return RunResult(
                status="done",
                result=decision.result,
                steps=step,
                cost_usd=tracker.total_usd,
                final_observation=observation,
            )

        if step >= task.constraints.max_steps:
            return _aborted("max_steps")

        try:
            action, usage = await executor.act(
                next_goal=decision.next_goal or "", observation=observation
            )
            tracker.add(
                model=usage.model,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
            )
        except CostCapExceeded:
            return _aborted("cost_cap")

        if isinstance(action, Goto) and not _domain_allowed(
            action.url, domain_allowlist
        ):
            return _aborted("domain_denied")

        sig = _action_signature(action)
        recent_actions.append(sig)
        if len(recent_actions) > same_action_repeat:
            recent_actions.pop(0)
        if (
            len(recent_actions) == same_action_repeat
            and len(set(recent_actions)) == 1
        ):
            return _aborted("action_loop")

        last_result = await browser.execute(action)

        if not last_result.ok:
            consecutive_errors += 1
            if consecutive_errors >= consecutive_errors_cap:
                return _aborted("error_loop")
        else:
            consecutive_errors = 0

        step += 1
        observation = await browser.observe(step=step)
        observation = observation.model_copy(
            update={"last_action_result": last_result}
        )
