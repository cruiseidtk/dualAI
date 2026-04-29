from __future__ import annotations

from dualai.schemas.observation import WtermError, WtermErrorType

_PATTERNS: list[tuple[str, WtermErrorType, bool]] = [
    ("timeout", WtermErrorType.timeout, True),
    ("selector not found", WtermErrorType.selector_not_found, True),
    ("no node found", WtermErrorType.selector_not_found, True),
    ("net::err", WtermErrorType.navigation_failed, True),
    ("navigation failed", WtermErrorType.navigation_failed, True),
    ("not visible", WtermErrorType.element_not_interactable, True),
    ("not interactable", WtermErrorType.element_not_interactable, True),
    ("disabled", WtermErrorType.element_not_interactable, True),
    ("sign in", WtermErrorType.auth_required, False),
    ("log in", WtermErrorType.auth_required, False),
    ("unauthorized", WtermErrorType.auth_required, False),
    ("401", WtermErrorType.auth_required, False),
    ("403", WtermErrorType.auth_required, False),
    ("rate limit", WtermErrorType.rate_limited, True),
    ("429", WtermErrorType.rate_limited, True),
]


def classify_exception(exc: BaseException) -> WtermError:
    msg = f"{type(exc).__name__}: {exc}".lower()
    for needle, err_type, recoverable in _PATTERNS:
        if needle in msg:
            return WtermError(type=err_type, message=str(exc), recoverable=recoverable)
    return WtermError(type=WtermErrorType.unknown, message=str(exc), recoverable=False)
