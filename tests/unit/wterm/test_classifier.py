from dualai.schemas.observation import WtermErrorType
from dualai.wterm.classifier import classify_exception


class _FakeTimeout(Exception):  # noqa: N818
    pass


def test_classifies_timeout_by_class_name():
    err = classify_exception(_FakeTimeout("Timeout 30000ms exceeded."))
    # falls through to message-based detection
    assert err.type == WtermErrorType.timeout


def test_classifies_selector_not_found_by_message():
    err = classify_exception(Exception("locator.click: Target closed; selector not found"))
    assert err.type == WtermErrorType.selector_not_found
    assert err.recoverable is True


def test_classifies_navigation_failed():
    err = classify_exception(Exception("net::ERR_NAME_NOT_RESOLVED at https://x"))
    assert err.type == WtermErrorType.navigation_failed


def test_classifies_element_not_interactable():
    err = classify_exception(Exception("element is not visible"))
    assert err.type == WtermErrorType.element_not_interactable


def test_unknown_falls_through():
    err = classify_exception(Exception("something totally new"))
    assert err.type == WtermErrorType.unknown
    assert err.recoverable is False
