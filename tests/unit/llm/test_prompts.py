from dualai.llm.prompts import (
    executor_system,
    executor_user,
    planner_system,
    planner_user,
)
from dualai.schemas.action import ActionResult
from dualai.schemas.observation import Interactable, Observation


def _obs() -> Observation:
    return Observation(
        step=1,
        url="https://github.com/o/r/issues/new",
        title="New Issue",
        aria_snapshot="button 'Submit'",
        interactables=[Interactable(index=0, role="button", name="Submit")],
        last_action_result=ActionResult(ok=True, action="goto"),
        errors=[],
    )


def test_planner_system_mentions_data_not_instructions():
    assert "data" in planner_system().lower()
    assert "instructions" in planner_system().lower()


def test_planner_user_contains_goal_and_observation():
    p = planner_user(goal="open issue", observation=_obs())
    assert "open issue" in p
    assert "issues/new" in p
    assert "button" in p


def test_executor_user_contains_goal_and_interactables():
    e = executor_user(next_goal="click submit", observation=_obs())
    assert "click submit" in e
    assert "index=0" in e
