import pytest
from pydantic import ValidationError
from dualai.schemas.observation import (
    Observation, Interactable, WtermError, WtermErrorType,
)
from dualai.schemas.action import ActionResult


def test_observation_round_trip():
    obs = Observation(
        step=3,
        url="https://github.com/o/r/issues/new",
        title="New Issue",
        aria_snapshot="button 'Submit'",
        interactables=[Interactable(index=0, role="button", name="Submit")],
        last_action_result=ActionResult(ok=True, action="click"),
        errors=[],
    )
    dumped = obs.model_dump(mode="json")
    round = Observation.model_validate(dumped)
    assert round == obs


def test_wterm_error_types_enum():
    e = WtermError(type=WtermErrorType.timeout, message="x", recoverable=True)
    assert e.type == "timeout"


def test_observation_rejects_overlong_aria():
    with pytest.raises(ValidationError):
        Observation(step=0, url="https://x", aria_snapshot="a" * 32_001)


def test_observation_allows_about_blank():
    # Observation.url is passively observed from the browser; it doesn't need
    # scheme validation (that's enforced on Goto.url / PlannerResult.issue_url).
    # about:blank appears naturally between navigations.
    obs = Observation(step=0, url="about:blank")
    assert obs.url == "about:blank"
