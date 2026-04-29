import pytest
from pydantic import ValidationError

from dualai.schemas.task import Constraints, Task


def test_task_parses_minimum_fields():
    t = Task(goal="open an issue", start_url="https://example.com")
    assert t.goal == "open an issue"
    assert t.constraints.max_steps == 20
    assert t.constraints.max_cost_usd == 0.50
    assert t.constraints.timeout_sec == 180


def test_task_rejects_empty_goal():
    with pytest.raises(ValidationError):
        Task(goal="", start_url="https://example.com")


def test_task_rejects_non_positive_max_steps():
    with pytest.raises(ValidationError):
        Task(goal="x", constraints=Constraints(max_steps=0))


def test_task_round_trip():
    t = Task(goal="x", start_url="https://example.com")
    assert Task.model_validate(t.model_dump(mode="json")) == t
