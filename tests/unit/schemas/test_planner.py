import pytest
from pydantic import ValidationError
from dualai.schemas.planner import PlannerDecision, PlannerResult


def test_in_progress_decision():
    d = PlannerDecision(thought="fill title", next_goal="type in title", done=False)
    assert d.done is False
    assert d.result is None


def test_done_decision_requires_result():
    d = PlannerDecision(
        thought="done",
        done=True,
        result=PlannerResult(issue_url="https://github.com/o/r/issues/1"),
    )
    assert d.done is True
    assert d.result.issue_url.endswith("/issues/1")


def test_done_without_result_fails():
    with pytest.raises(ValidationError):
        PlannerDecision(thought="done", done=True)


def test_in_progress_without_next_goal_fails():
    with pytest.raises(ValidationError):
        PlannerDecision(thought="x", done=False)


def test_planner_decision_round_trip():
    d = PlannerDecision(
        thought="done", done=True,
        result=PlannerResult(issue_url="https://github.com/o/r/issues/1"),
    )
    assert PlannerDecision.model_validate(d.model_dump(mode="json")) == d
