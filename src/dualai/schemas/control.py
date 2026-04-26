"""Wire protocol between split planner and executor processes.

The two halves of the agent live in separate terminals and talk over
TCP loopback. All messages are Pydantic-validated, JSON-line framed.

planner → executor:
    Start       — first message, hands over goal + start_url.
    NextGoal    — continue: run one executor step toward this sub-goal.
    End         — terminate cleanly with a final status.

executor → planner:
    StepReport  — after every browser step (including the initial
                  observation at step 0, where action/action_result/usage
                  are all None).
    ExecutorFault — executor failed to even attempt a step (e.g. LLM
                    backend error). Planner decides whether to abort.
"""
from __future__ import annotations

from typing import Annotated, Literal, Union

from pydantic import BaseModel, Field

from dualai.schemas._validators import HttpUrlStr
from dualai.schemas.action import Action, ActionResult
from dualai.schemas.observation import Observation
from dualai.schemas.planner import PlannerResult


class Start(BaseModel):
    """First message from planner. Hands the executor everything it
    needs. ``start_url`` is optional — when ``None`` the executor
    leaves the browser cold (pure code/shell task). Constraints are
    planner-side concerns and not echoed."""

    type: Literal["start"] = "start"
    goal: str = Field(min_length=1, max_length=4_000)
    start_url: HttpUrlStr | None = None


class NextGoal(BaseModel):
    type: Literal["next_goal"] = "next_goal"
    step: int = Field(ge=0)
    next_goal: str = Field(min_length=1)


class End(BaseModel):
    type: Literal["end"] = "end"
    status: Literal["done", "aborted"]
    reason: str = ""
    result: PlannerResult | None = None


PlannerMessage = Annotated[
    Union[Start, NextGoal, End],
    Field(discriminator="type"),
]


class StepReport(BaseModel):
    """Executor → planner after each browser step.

    On step 0 (initial observation, before any action ran), `action`,
    `action_result`, `executor_tokens_in`, `executor_tokens_out` and
    `executor_model` are all None.
    """

    type: Literal["step_report"] = "step_report"
    step: int = Field(ge=0)
    observation: Observation
    action: Action | None = None
    action_result: ActionResult | None = None
    executor_tokens_in: int | None = Field(default=None, ge=0)
    executor_tokens_out: int | None = Field(default=None, ge=0)
    executor_model: str | None = None


class ExecutorFault(BaseModel):
    type: Literal["executor_fault"] = "executor_fault"
    step: int = Field(ge=0)
    error: str = Field(max_length=4_000)


ExecutorMessage = Annotated[
    Union[StepReport, ExecutorFault],
    Field(discriminator="type"),
]
