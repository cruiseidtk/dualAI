from enum import Enum
from typing import Annotated
from pydantic import BaseModel, Field
from dualai.schemas.action import ActionResult
from dualai.schemas._validators import HttpUrlStr


class WtermErrorType(str, Enum):
    timeout = "timeout"
    selector_not_found = "selector_not_found"
    navigation_failed = "navigation_failed"
    element_not_interactable = "element_not_interactable"
    auth_required = "auth_required"
    rate_limited = "rate_limited"
    unknown = "unknown"


class WtermError(BaseModel):
    type: WtermErrorType
    message: str = Field(max_length=4_000)
    recoverable: bool = True


class Interactable(BaseModel):
    index: int = Field(ge=0)
    role: str
    name: str = Field(default="", max_length=512)
    value: str | None = Field(default=None, max_length=2_048)


class Observation(BaseModel):
    step: int = Field(ge=0)
    url: Annotated[HttpUrlStr, Field(max_length=2_048)]
    title: str = Field(default="", max_length=512)
    aria_snapshot: str = Field(default="", max_length=32_000)
    interactables: list[Interactable] = Field(default_factory=list, max_length=500)
    last_action_result: ActionResult | None = None
    errors: list[WtermError] = Field(default_factory=list, max_length=50)
