import pytest
from pydantic import TypeAdapter, ValidationError
from dualai.schemas.action import (
    Action,
    ActionResult,
    Bash,
    Click,
    EditFile,
    Extract,
    Goto,
    ListDir,
    Noop,
    ReadFile,
    Scroll,
    TypeText,
    Wait,
    WriteFile,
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


# ── new tools ──────────────────────────────────────────────────────────


def test_parses_shell_and_fs_actions():
    assert isinstance(
        ActionAdapter.validate_python({"action": "bash", "command": "ls"}),
        Bash,
    )
    assert isinstance(
        ActionAdapter.validate_python(
            {"action": "read_file", "path": "README.md"}
        ),
        ReadFile,
    )
    assert isinstance(
        ActionAdapter.validate_python(
            {"action": "write_file", "path": "x.txt", "content": "hi"}
        ),
        WriteFile,
    )
    assert isinstance(
        ActionAdapter.validate_python(
            {
                "action": "edit_file",
                "path": "x.py",
                "old_string": "a",
                "new_string": "b",
            }
        ),
        EditFile,
    )
    assert isinstance(
        ActionAdapter.validate_python({"action": "list_dir", "path": "."}),
        ListDir,
    )


def test_bash_requires_non_empty_command():
    with pytest.raises(ValidationError):
        ActionAdapter.validate_python({"action": "bash", "command": ""})


def test_bash_timeout_caps_at_600s():
    with pytest.raises(ValidationError):
        ActionAdapter.validate_python(
            {"action": "bash", "command": "sleep 1", "timeout_sec": 9999}
        )


def test_edit_file_rejects_empty_old_string():
    with pytest.raises(ValidationError):
        ActionAdapter.validate_python(
            {
                "action": "edit_file",
                "path": "x",
                "old_string": "",
                "new_string": "y",
            }
        )


def test_action_result_carries_text_and_truncation():
    r = ActionResult(
        ok=True,
        action="bash",
        text="hello world",
        exit_code=0,
        truncated=False,
    )
    assert r.text == "hello world"
    assert r.exit_code == 0
    assert r.truncated is False


def test_action_round_trip_bash():
    a = ActionAdapter.validate_python(
        {"action": "bash", "command": "echo hi", "timeout_sec": 5}
    )
    dumped = a.model_dump(mode="json")
    assert ActionAdapter.validate_python(dumped) == a
