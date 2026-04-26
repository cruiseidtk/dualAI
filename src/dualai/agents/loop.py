from __future__ import annotations

import time

from dualai.agents.executor import Executor
from dualai.agents.planner import Planner
from dualai.browser.driver import BrowserDriver
from dualai.observability.broadcast import EventBroadcaster
from dualai.observability.cost import CostCapExceeded, CostTracker, ModelPricing
from dualai.schemas.action import Action, BROWSER_ACTIONS
from dualai.schemas.action import ActionResult as AR
from dualai.schemas.observation import (
    TOOL_OUTPUT_RING_SIZE,
    Observation,
    ToolOutput,
    make_tool_output,
)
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


def _push_tool_output(ring: list[ToolOutput], action: Action, result: AR) -> None:
    """Update the planner-visible tool-output ring.

    Browser actions don't go through here — their effect is captured by
    the next page observation. Only shell + filesystem (and any future
    non-page tool) is summarised.
    """
    if action.action in BROWSER_ACTIONS or action.action == "noop":
        return
    ring.append(make_tool_output(result))
    while len(ring) > TOOL_OUTPUT_RING_SIZE:
        ring.pop(0)


def _attach_ring(obs: Observation, ring: list[ToolOutput]) -> Observation:
    return obs.model_copy(update={"tool_outputs": list(ring)})


def _is_action_loop(
    sigs: list[tuple], oks: list[bool], same_action_repeat: int
) -> bool:
    """Action-loop abort fires only when the SAME action has FAILED
    ``same_action_repeat`` times in a row. Repeated *successful* identical
    actions (e.g. ``bash("ls")`` for re-checking) are legitimate."""
    if len(sigs) < same_action_repeat:
        return False
    tail_sigs = sigs[-same_action_repeat:]
    tail_oks = oks[-same_action_repeat:]
    return len(set(tail_sigs)) == 1 and not any(tail_oks)


async def run_loop(
    *,
    task: Task,
    browser: BrowserDriver,
    planner: Planner,
    executor: Executor,
    consecutive_errors_cap: int = 3,
    same_action_repeat: int = 3,
    cost_tracker: CostTracker | None = None,
    broadcaster: EventBroadcaster | None = None,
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
            consecutive_errors_cap=consecutive_errors_cap,
            same_action_repeat=same_action_repeat,
            tracker=tracker,
            broadcaster=broadcaster,
        )
    finally:
        await browser.close()


async def _publish(b: EventBroadcaster | None, event: dict) -> None:
    if b is not None:
        await b.publish(event)


async def _drive(
    *,
    task: Task,
    browser: BrowserDriver,
    planner: Planner,
    executor: Executor,
    consecutive_errors_cap: int,
    same_action_repeat: int,
    tracker: CostTracker,
    broadcaster: EventBroadcaster | None,
) -> RunResult:
    start = time.monotonic()
    step = 0
    tool_ring: list[ToolOutput] = []
    observation = _attach_ring(await browser.observe(step=step), tool_ring)
    recent_sigs: list[tuple] = []
    recent_oks: list[bool] = []
    consecutive_errors = 0

    async def _aborted(reason: str) -> RunResult:
        result = RunResult(
            status="aborted",
            reason=reason,
            steps=step,
            cost_usd=tracker.total_usd,
            final_observation=observation,
        )
        await _publish(
            broadcaster, {"type": "aborted", "reason": reason, "step": step}
        )
        return result

    while True:
        if time.monotonic() - start > task.constraints.timeout_sec:
            return await _aborted("timeout")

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
            return await _aborted("cost_cap")

        await _publish(
            broadcaster,
            {
                "type": "planner",
                "step": step,
                "thought": decision.thought,
                "next_goal": decision.next_goal,
                "done": decision.done,
                "tokens_in": usage.input_tokens,
                "tokens_out": usage.output_tokens,
            },
        )

        if decision.done:
            result = RunResult(
                status="done",
                result=decision.result,
                steps=step,
                cost_usd=tracker.total_usd,
                final_observation=observation,
            )
            await _publish(
                broadcaster,
                {
                    "type": "done",
                    "step": step,
                    "result": decision.result.model_dump(mode="json")
                    if decision.result
                    else None,
                },
            )
            return result

        if step >= task.constraints.max_steps:
            return await _aborted("max_steps")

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
            return await _aborted("cost_cap")

        await _publish(
            broadcaster,
            {
                "type": "executor",
                "step": step,
                "action": action.model_dump(mode="json"),
                "tokens_in": usage.input_tokens,
                "tokens_out": usage.output_tokens,
            },
        )

        last_result = await browser.execute(action)
        _push_tool_output(tool_ring, action, last_result)

        recent_sigs.append(_action_signature(action))
        recent_oks.append(last_result.ok)
        if len(recent_sigs) > same_action_repeat:
            recent_sigs.pop(0)
            recent_oks.pop(0)
        if _is_action_loop(recent_sigs, recent_oks, same_action_repeat):
            return await _aborted("action_loop")

        await _publish(
            broadcaster,
            {
                "type": "action_result",
                "step": step,
                "ok": last_result.ok,
                "error": last_result.error,
                "extracted": last_result.extracted_value,
                "text": last_result.text,
                "exit_code": last_result.exit_code,
                "truncated": last_result.truncated,
            },
        )

        if not last_result.ok:
            consecutive_errors += 1
            if consecutive_errors >= consecutive_errors_cap:
                return await _aborted("error_loop")
        else:
            consecutive_errors = 0

        step += 1
        next_obs = await browser.observe(step=step)
        next_obs = next_obs.model_copy(
            update={"last_action_result": last_result}
        )
        observation = _attach_ring(next_obs, tool_ring)
