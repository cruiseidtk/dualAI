from enum import Enum
from pydantic import BaseModel, Field
from dualai.schemas.action import ActionResult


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
    message: str
    recoverable: bool = True


class Interactable(BaseModel):
    index: int = Field(ge=0)
    role: str
    name: str = ""
    value: str | None = None


class Observation(BaseModel):
    step: int = Field(ge=0)
    url: str
    title: str = ""
    aria_snapshot: str = ""
    interactables: list[Interactable] = Field(default_factory=list)
    last_action_result: ActionResult | None = None
    errors: list[WtermError] = Field(default_factory=list)
