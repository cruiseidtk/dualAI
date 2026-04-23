import pytest
from pydantic import TypeAdapter, ValidationError
from dualai.schemas.action import (
    Action, Goto, Click, TypeText, Wait, Scroll, Extract, Noop, ActionResult,
)

ActionAdapter = TypeAdapter(Action)


def test_parses_each_primitive():
    assert isinstance(ActionAdapter.validate_python({"action": "goto", "url": "https://x"}), Goto)
    assert isinstance(ActionAdapter.validate_python({"action": "click", "index": 1}), Click)
    assert isinstance(
        ActionAdapter.validate_python({"action": "type", "index": 0, "text": "hi"}),
        TypeText,
    )
    assert isinstance(
        ActionAdapter.validate_python({"action": "wait", "for": "load"}),
        Wait,
    )
    assert isinstance(
        ActionAdapter.validate_python({"action": "scroll", "direction": "down", "amount": 500}),
        Scroll,
    )
    assert isinstance(
        ActionAdapter.validate_python({"action": "extract", "index": 2, "attr": "href"}),
        Extract,
    )
    assert isinstance(
        ActionAdapter.validate_python({"action": "noop", "reason": "re-observe"}),
        Noop,
    )


def test_rejects_unknown_action():
    with pytest.raises(ValidationError):
        ActionAdapter.validate_python({"action": "frobnicate"})


def test_click_requires_index():
    with pytest.raises(ValidationError):
        ActionAdapter.validate_python({"action": "click"})


def test_action_result_ok_and_error():
    r = ActionResult(ok=True, action="click")
    assert r.ok is True
    assert r.error is None
    e = ActionResult(ok=False, action="click", error="not interactable")
    assert e.ok is False


def test_action_round_trip_goto():
    a = ActionAdapter.validate_python({"action": "goto", "url": "https://x"})
    dumped = a.model_dump(mode="json")
    assert ActionAdapter.validate_python(dumped) == a


def test_goto_rejects_javascript_url():
    with pytest.raises(ValidationError):
        ActionAdapter.validate_python({"action": "goto", "url": "javascript:alert(1)"})


def test_goto_rejects_file_url():
    with pytest.raises(ValidationError):
        ActionAdapter.validate_python({"action": "goto", "url": "file:///etc/passwd"})
