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


def test_make_tool_output_respects_max_length():
    """The trim marker must NOT push text past TOOL_OUTPUT_MAX_CHARS —
    Pydantic enforces that as a hard cap on the field."""
    from dualai.schemas.action import ActionResult
    from dualai.schemas.observation import (
        TOOL_OUTPUT_MAX_CHARS,
        make_tool_output,
    )

    # Exactly at the boundary
    result = ActionResult(
        ok=True,
        action="bash",
        text="A" * (TOOL_OUTPUT_MAX_CHARS + 100),
    )
    out = make_tool_output(result)
    assert len(out.text) <= TOOL_OUTPUT_MAX_CHARS
    assert out.truncated is True
    assert out.text.endswith("trimmed for planner…]")


def test_make_tool_output_short_text_unchanged():
    from dualai.schemas.action import ActionResult
    from dualai.schemas.observation import make_tool_output

    out = make_tool_output(
        ActionResult(ok=True, action="bash", text="hello world")
    )
    assert out.text == "hello world"
    assert out.truncated is False
