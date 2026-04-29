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
        thought="done",
        done=True,
        result=PlannerResult(issue_url="https://github.com/o/r/issues/1"),
    )
    assert PlannerDecision.model_validate(d.model_dump(mode="json")) == d


def test_planner_result_summary_only():
    """Code/shell tasks have no URL — summary alone is a valid result."""
    r = PlannerResult(summary="patched greet() to return 'world'")
    assert r.issue_url is None
    assert r.summary.startswith("patched")


def test_planner_result_artifact_only():
    r = PlannerResult(artifact="src/dualai/cli.py")
    assert r.artifact == "src/dualai/cli.py"


def test_planner_result_requires_at_least_one_field():
    with pytest.raises(ValidationError):
        PlannerResult()


def test_planner_result_combined():
    """All three fields are independent; combining is allowed."""
    r = PlannerResult(
        issue_url="https://github.com/o/r/issues/1",
        summary="opened bug report",
        artifact="reports/bug-2026-04-26.md",
    )
    assert r.issue_url and r.summary and r.artifact
