from typing import Annotated, Literal, Union
from pydantic import BaseModel, Field
from dualai.schemas._validators import HttpUrlStr


# ── Browser actions ──────────────────────────────────────────────────────


class Goto(BaseModel):
    action: Literal["goto"] = "goto"
    url: HttpUrlStr


class Click(BaseModel):
    action: Literal["click"] = "click"
    index: int = Field(ge=0)


class TypeText(BaseModel):
    action: Literal["type"] = "type"
    index: int = Field(ge=0)
    text: str
    press_enter: bool = False


class Wait(BaseModel):
    action: Literal["wait"] = "wait"
    for_: Literal["load", "selector"] = Field(default="load", alias="for")
    value: str | None = None
    timeout_ms: int = Field(default=5000, gt=0)

    model_config = {"populate_by_name": True}


class Scroll(BaseModel):
    action: Literal["scroll"] = "scroll"
    direction: Literal["up", "down"] = "down"
    amount: int = 500


class Extract(BaseModel):
    action: Literal["extract"] = "extract"
    index: int = Field(ge=0)
    attr: str = "href"


# ── Shell + Filesystem actions ───────────────────────────────────────────


class Bash(BaseModel):
    action: Literal["bash"] = "bash"
    command: str = Field(min_length=1, max_length=8_000)
    timeout_sec: int = Field(default=30, gt=0, le=600)


class ReadFile(BaseModel):
    action: Literal["read_file"] = "read_file"
    path: str = Field(min_length=1, max_length=4_000)
    offset: int = Field(default=0, ge=0)
    limit: int | None = Field(default=None, gt=0, le=10_000)


class WriteFile(BaseModel):
    action: Literal["write_file"] = "write_file"
    path: str = Field(min_length=1, max_length=4_000)
    content: str = Field(max_length=2_000_000)


class EditFile(BaseModel):
    action: Literal["edit_file"] = "edit_file"
    path: str = Field(min_length=1, max_length=4_000)
    old_string: str = Field(min_length=1, max_length=200_000)
    new_string: str = Field(max_length=200_000)
    replace_all: bool = False


class ListDir(BaseModel):
    action: Literal["list_dir"] = "list_dir"
    path: str = Field(default=".", min_length=1, max_length=4_000)


# ── Misc ────────────────────────────────────────────────────────────────


class Noop(BaseModel):
    action: Literal["noop"] = "noop"
    reason: str


Action = Annotated[
    Union[
        Goto,
        Click,
        TypeText,
        Wait,
        Scroll,
        Extract,
        Bash,
        ReadFile,
        WriteFile,
        EditFile,
        ListDir,
        Noop,
    ],
    Field(discriminator="action"),
]


# Action category — used by the ToolHost router to dispatch.
BROWSER_ACTIONS = frozenset({"goto", "click", "type", "wait", "scroll", "extract"})
SHELL_ACTIONS = frozenset({"bash"})
FILESYSTEM_ACTIONS = frozenset({"read_file", "write_file", "edit_file", "list_dir"})


class ActionResult(BaseModel):
    """Generic result envelope, shared across browser, shell, and fs.

    Field meanings by action category:
      - **browser**: ``error`` / ``extracted_value`` only.
      - **bash**: ``text`` (stdout+stderr merged), ``exit_code``,
        ``truncated`` if output was capped.
      - **read_file** / **list_dir**: ``text`` (file content / listing),
        ``truncated`` when capped.
      - **write_file** / **edit_file**: ``text`` may carry a short
        confirmation line; ``error`` on failure (path traversal,
        edit-string not found, etc.).
    """

    ok: bool
    action: str
    error: str | None = None
    extracted_value: str | None = None
    text: str | None = None
    exit_code: int | None = None
    truncated: bool = False
