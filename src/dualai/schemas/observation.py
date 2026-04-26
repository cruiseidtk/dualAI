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
    message: str = Field(max_length=4_000)
    recoverable: bool = True


class Interactable(BaseModel):
    index: int = Field(ge=0)
    role: str
    name: str = Field(default="", max_length=512)
    value: str | None = Field(default=None, max_length=2_048)


# Per-tool-result memory the planner sees. Capped per-entry.
TOOL_OUTPUT_MAX_CHARS = 2_048
TOOL_OUTPUT_RING_SIZE = 3


class ToolOutput(BaseModel):
    """Compact summary of one shell / filesystem result, for planner context.

    Browser actions don't go through this — the page state itself is the
    observation for them. ``text`` is hard-capped, separate from the
    tool's own truncation, so we never explode the planner's context.
    """

    action: str = Field(max_length=64)
    ok: bool
    text: str = Field(default="", max_length=TOOL_OUTPUT_MAX_CHARS)
    error: str | None = Field(default=None, max_length=1_024)
    truncated: bool = False


_TRIM_MARKER = "\n[…trimmed for planner…]"


def make_tool_output(result: ActionResult) -> ToolOutput:
    """Coerce an ActionResult into the trimmed planner-visible form.

    Total ``text`` length stays within ``TOOL_OUTPUT_MAX_CHARS`` *including*
    the trim marker — Pydantic enforces that cap on the field, so we must
    leave room for the suffix before slicing.
    """
    text = result.text or ""
    truncated = result.truncated
    if len(text) > TOOL_OUTPUT_MAX_CHARS:
        budget = TOOL_OUTPUT_MAX_CHARS - len(_TRIM_MARKER)
        text = text[:budget] + _TRIM_MARKER
        truncated = True
    return ToolOutput(
        action=result.action,
        ok=result.ok,
        text=text,
        error=result.error,
        truncated=truncated,
    )


class Observation(BaseModel):
    step: int = Field(ge=0)
    url: str = Field(default="", max_length=2_048)
    title: str = Field(default="", max_length=512)
    aria_snapshot: str = Field(default="", max_length=32_000)
    interactables: list[Interactable] = Field(default_factory=list, max_length=500)
    last_action_result: ActionResult | None = None
    errors: list[WtermError] = Field(default_factory=list, max_length=50)
    tool_outputs: list[ToolOutput] = Field(
        default_factory=list, max_length=TOOL_OUTPUT_RING_SIZE
    )
