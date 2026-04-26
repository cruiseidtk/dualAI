import pytest
from pydantic import TypeAdapter, ValidationError

from dualai.schemas.action import ActionResult, Click
from dualai.schemas.control import (
    End,
    ExecutorFault,
    ExecutorMessage,
    NextGoal,
    PlannerMessage,
    Start,
    StepReport,
)
from dualai.schemas.observation import Observation
from dualai.schemas.planner import PlannerResult

_PLANNER = TypeAdapter(PlannerMessage)
_EXECUTOR = TypeAdapter(ExecutorMessage)


def _obs(step: int = 0) -> Observation:
    return Observation(step=step, url="https://example.com", title="ok")


def test_start_round_trip():
    msg = Start(goal="open an issue", start_url="https://example.com")
    parsed = _PLANNER.validate_python(msg.model_dump(mode="json"))
    assert isinstance(parsed, Start)
    assert parsed.goal == "open an issue"
    assert parsed.start_url == "https://example.com"


def test_next_goal_requires_non_empty():
    with pytest.raises(ValidationError):
        NextGoal(step=0, next_goal="")


def test_end_done_with_result():
    msg = End(status="done", result=PlannerResult(issue_url="https://x.dev/1"))
    parsed = _PLANNER.validate_python(msg.model_dump(mode="json"))
    assert isinstance(parsed, End)
    assert parsed.status == "done"
    assert parsed.result and parsed.result.issue_url == "https://x.dev/1"


def test_step_report_initial_has_no_action():
    msg = StepReport(step=0, observation=_obs())
    parsed = _EXECUTOR.validate_python(msg.model_dump(mode="json"))
    assert isinstance(parsed, StepReport)
    assert parsed.action is None
    assert parsed.executor_tokens_in is None


def test_step_report_with_action():
    msg = StepReport(
        step=1,
        observation=_obs(step=1),
        action=Click(index=3),
        action_result=ActionResult(ok=True, action="click"),
        executor_tokens_in=120,
        executor_tokens_out=40,
        executor_model="claude-sonnet-4-6",
    )
    parsed = _EXECUTOR.validate_python(msg.model_dump(mode="json"))
    assert isinstance(parsed, StepReport)
    assert isinstance(parsed.action, Click)
    assert parsed.executor_tokens_in == 120


def test_executor_fault_round_trip():
    msg = ExecutorFault(step=2, error="LLM 500")
    parsed = _EXECUTOR.validate_python(msg.model_dump(mode="json"))
    assert isinstance(parsed, ExecutorFault)
    assert parsed.error == "LLM 500"


def test_planner_message_discriminator_rejects_unknown_type():
    with pytest.raises(ValidationError):
        _PLANNER.validate_python({"type": "nope"})


def test_executor_tokens_must_be_non_negative():
    with pytest.raises(ValidationError):
        StepReport(step=1, observation=_obs(step=1), executor_tokens_in=-1)
