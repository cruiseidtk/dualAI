"""Split-process planner / executor loops.

`run_loop` (in `loop.py`) is the in-process driver used by the HTTP API.
This module is the IPC variant used by the `dualai planner` and
`dualai executor` CLI subcommands. The two halves are deliberately
asymmetric:

- The **planner** owns all safety valves: timeout, max_steps,
  consecutive errors, action-loop detector, cost cap. It is the brain.
- The **executor** is dumb: receives a sub-goal, runs one Executor LLM
  + browser step, returns the new observation. No bookkeeping.

The wire protocol lives in `dualai.schemas.control`; transport in
`dualai.observability.control`.
"""

from __future__ import annotations

import time

from dualai.agents.executor import Executor
from dualai.agents.loop import (
    DEFAULT_PRICING,
    _action_signature,
    _attach_ring,
    _is_action_loop,
    _push_tool_output,
)
from dualai.agents.planner import Planner
from dualai.observability.broadcast import EventBroadcaster
from dualai.observability.control import (
    ChannelClosed,
    ControlClient,
    ControlServer,
)
from dualai.observability.cost import CostCapExceeded, CostTracker
from dualai.schemas.control import (
    End,
    ExecutorFault,
    NextGoal,
    Start,
    StepReport,
)
from dualai.schemas.observation import ToolOutput
from dualai.schemas.result import RunResult
from dualai.schemas.task import Task


async def _publish(b: EventBroadcaster | None, event: dict) -> None:
    if b is not None:
        await b.publish(event)


async def run_planner_loop(
    *,
    task: Task,
    planner: Planner,
    client: ControlClient,
    broadcaster: EventBroadcaster | None = None,
    consecutive_errors_cap: int = 3,
    same_action_repeat: int = 3,
    cost_tracker: CostTracker | None = None,
) -> RunResult:
    """Planner-process side of the split loop.

    Sends `Start`, then alternates: receive `StepReport` → run planner LLM
    → either `NextGoal` (continue) or `End` (terminate). All safety
    valves live here.
    """
    tracker = cost_tracker or CostTracker(
        cap_usd=task.constraints.max_cost_usd, pricing=DEFAULT_PRICING
    )
    start_t = time.monotonic()
    step = 0
    recent_sigs: list[tuple] = []
    recent_oks: list[bool] = []
    consecutive_errors = 0

    await client.send(
        Start(
            goal=task.goal,
            start_url=str(task.start_url) if task.start_url else None,
        )
    )

    initial = await client.recv()
    if not isinstance(initial, StepReport):
        await client.send(End(status="aborted", reason="protocol_error"))
        return RunResult(
            status="aborted",
            reason="protocol_error",
            steps=0,
            cost_usd=0.0,
        )
    observation = initial.observation

    async def _terminate(reason: str) -> RunResult:
        await client.send(End(status="aborted", reason=reason))
        await _publish(broadcaster, {"type": "aborted", "reason": reason, "step": step})
        return RunResult(
            status="aborted",
            reason=reason,
            steps=step,
            cost_usd=tracker.total_usd,
            final_observation=observation,
        )

    while True:
        if time.monotonic() - start_t > task.constraints.timeout_sec:
            return await _terminate("timeout")

        try:
            decision, usage = await planner.decide(goal=task.goal, observation=observation)
            tracker.add(
                model=usage.model,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
            )
        except CostCapExceeded:
            return await _terminate("cost_cap")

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
            await client.send(End(status="done", result=decision.result))
            await _publish(
                broadcaster,
                {
                    "type": "done",
                    "step": step,
                    "result": decision.result.model_dump(mode="json") if decision.result else None,
                },
            )
            return RunResult(
                status="done",
                result=decision.result,
                steps=step,
                cost_usd=tracker.total_usd,
                final_observation=observation,
            )

        if step >= task.constraints.max_steps:
            return await _terminate("max_steps")

        await client.send(NextGoal(step=step, next_goal=decision.next_goal or ""))

        try:
            report = await client.recv()
        except ChannelClosed as e:
            await _publish(
                broadcaster,
                {
                    "type": "aborted",
                    "reason": "executor_disconnected",
                    "step": step,
                    "detail": str(e),
                },
            )
            return RunResult(
                status="aborted",
                reason="executor_disconnected",
                steps=step,
                cost_usd=tracker.total_usd,
                final_observation=observation,
            )

        if isinstance(report, ExecutorFault):
            consecutive_errors += 1
            await _publish(
                broadcaster,
                {
                    "type": "action_result",
                    "step": step + 1,
                    "ok": False,
                    "error": report.error,
                },
            )
            if consecutive_errors >= consecutive_errors_cap:
                return await _terminate("error_loop")
            # Without an updated observation we cannot make progress.
            return await _terminate("executor_fault")

        assert isinstance(report, StepReport)
        if report.executor_tokens_in is not None and report.executor_model:
            try:
                tracker.add(
                    model=report.executor_model,
                    input_tokens=report.executor_tokens_in,
                    output_tokens=report.executor_tokens_out or 0,
                )
            except CostCapExceeded:
                return await _terminate("cost_cap")

        if report.action is not None:
            await _publish(
                broadcaster,
                {
                    "type": "executor",
                    "step": step,
                    "action": report.action.model_dump(mode="json"),
                    "tokens_in": report.executor_tokens_in or 0,
                    "tokens_out": report.executor_tokens_out or 0,
                },
            )
            recent_sigs.append(_action_signature(report.action))
            recent_oks.append(report.action_result.ok if report.action_result else True)
            if len(recent_sigs) > same_action_repeat:
                recent_sigs.pop(0)
                recent_oks.pop(0)
            if _is_action_loop(recent_sigs, recent_oks, same_action_repeat):
                return await _terminate("action_loop")

        if report.action_result is not None:
            await _publish(
                broadcaster,
                {
                    "type": "action_result",
                    "step": step,
                    "ok": report.action_result.ok,
                    "error": report.action_result.error,
                    "extracted": report.action_result.extracted_value,
                    "text": report.action_result.text,
                    "exit_code": report.action_result.exit_code,
                    "truncated": report.action_result.truncated,
                },
            )
            if report.action_result.ok:
                consecutive_errors = 0
            else:
                consecutive_errors += 1
                if consecutive_errors >= consecutive_errors_cap:
                    return await _terminate("error_loop")

        step = report.step
        observation = report.observation


async def run_executor_loop(
    *,
    executor: Executor,
    server: ControlServer,
    tool_host_factory,
    broadcaster: EventBroadcaster | None = None,
) -> None:
    """Executor-process side of the split loop.

    Waits for `Start`, builds the tool host via
    ``tool_host_factory(start_url)`` (``start_url`` may be ``None`` for
    pure code/shell tasks), sends step 0 observation, then alternates:
    receive `NextGoal` → run Executor LLM + tool → send `StepReport`.
    Returns when the planner sends `End` or disconnects.
    """
    await server.wait_for_planner()

    start_msg = await server.recv()
    if not isinstance(start_msg, Start):
        raise RuntimeError(f"executor: expected Start, got {type(start_msg).__name__}")

    await _publish(
        broadcaster,
        {
            "type": "executor_recv_start",
            "step": 0,
            "goal": start_msg.goal,
            "start_url": start_msg.start_url,
        },
    )

    host = tool_host_factory(start_msg.start_url)
    await host.start()

    step = 0
    tool_ring: list[ToolOutput] = []
    observation = _attach_ring(await host.observe(step=step), tool_ring)
    await server.send(StepReport(step=step, observation=observation))

    try:
        while True:
            try:
                msg = await server.recv()
            except ChannelClosed:
                await _publish(
                    broadcaster,
                    {
                        "type": "executor_recv_end",
                        "step": step,
                        "reason": "planner_disconnected",
                    },
                )
                return
            if isinstance(msg, End):
                await _publish(
                    broadcaster,
                    {
                        "type": "executor_recv_end",
                        "step": step,
                        "status": msg.status,
                        "reason": msg.reason,
                    },
                )
                return
            assert isinstance(msg, NextGoal)

            await _publish(
                broadcaster,
                {
                    "type": "executor_recv_goal",
                    "step": msg.step,
                    "next_goal": msg.next_goal,
                },
            )

            try:
                action, usage = await executor.act(next_goal=msg.next_goal, observation=observation)
            except Exception as exc:  # noqa: BLE001
                await _publish(
                    broadcaster,
                    {
                        "type": "action_result",
                        "step": step + 1,
                        "ok": False,
                        "error": str(exc),
                    },
                )
                await _publish(
                    broadcaster,
                    {
                        "type": "executor_fault",
                        "step": step + 1,
                        "error": str(exc),
                    },
                )
                await server.send(ExecutorFault(step=step + 1, error=str(exc)))
                continue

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
            action_result = await host.execute(action)
            await _publish(
                broadcaster,
                {
                    "type": "action_result",
                    "step": step,
                    "ok": action_result.ok,
                    "error": action_result.error,
                    "extracted": action_result.extracted_value,
                    "text": action_result.text,
                    "exit_code": action_result.exit_code,
                    "truncated": action_result.truncated,
                },
            )
            _push_tool_output(tool_ring, action, action_result)
            step += 1
            new_obs = await host.observe(step=step)
            new_obs = new_obs.model_copy(update={"last_action_result": action_result})
            new_obs = _attach_ring(new_obs, tool_ring)
            await server.send(
                StepReport(
                    step=step,
                    observation=new_obs,
                    action=action,
                    action_result=action_result,
                    executor_tokens_in=usage.input_tokens,
                    executor_tokens_out=usage.output_tokens,
                    executor_model=usage.model,
                )
            )
            observation = new_obs
    finally:
        await host.close()
