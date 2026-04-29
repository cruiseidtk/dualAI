from __future__ import annotations

from typing import Annotated

from pydantic import AfterValidator

_ALLOWED_SCHEMES = ("http://", "https://")


def _validate_http_url(v: str) -> str:
    if not isinstance(v, str) or not v:
        raise ValueError("url must be a non-empty string")
    if not v.lower().startswith(_ALLOWED_SCHEMES):
        raise ValueError("url must start with http:// or https://")
    return v


HttpUrlStr = Annotated[str, AfterValidator(_validate_http_url)]
