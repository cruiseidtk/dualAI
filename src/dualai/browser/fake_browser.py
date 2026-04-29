from __future__ import annotations

from dataclasses import dataclass, field

from dualai.schemas.action import Action, ActionResult
from dualai.schemas.observation import Interactable, Observation


@dataclass
class FakePage:
    url: str
    title: str = ""
    interactables: list[Interactable] = field(default_factory=list)
    aria_snapshot: str = ""
    # index -> {attr: value}
    extractables: dict[int, dict[str, str]] = field(default_factory=dict)


class FakeBrowser:
    """In-memory browser state machine used for mocked E2E tests."""

    def __init__(
        self,
        initial_page: FakePage,
        pages: dict[str, FakePage] | None = None,
        transitions: dict[tuple[str, int], FakePage] | None = None,
    ) -> None:
        self._current = initial_page
        self._pages: dict[str, FakePage] = {initial_page.url: initial_page, **(pages or {})}
        self._transitions = transitions or {}
        self._started = False

    async def start(self) -> None:
        self._started = True

    async def close(self) -> None:
        self._started = False

    async def observe(self, *, step: int) -> Observation:
        p = self._current
        return Observation(
            step=step,
            url=p.url,
            title=p.title,
            aria_snapshot=p.aria_snapshot,
            interactables=list(p.interactables),
            last_action_result=None,
            errors=[],
        )

    async def execute(self, action: Action) -> ActionResult:
        name = action.action
        if name == "noop":
            return ActionResult(ok=True, action="noop")
        if name == "goto":
            target = self._pages.get(action.url)
            if target is None:
                return ActionResult(ok=False, action="goto", error=f"unknown url: {action.url}")
            self._current = target
            return ActionResult(ok=True, action="goto")
        if name == "click":
            if not self._has_index(action.index):
                return ActionResult(ok=False, action="click", error=f"bad index: {action.index}")
            self._maybe_transition("click", action.index)
            return ActionResult(ok=True, action="click")
        if name == "type":
            if not self._has_index(action.index):
                return ActionResult(ok=False, action="type", error=f"bad index: {action.index}")
            self._update_value(action.index, action.text)
            if action.press_enter:
                self._maybe_transition("submit", action.index)
            return ActionResult(ok=True, action="type")
        if name == "wait":
            return ActionResult(ok=True, action="wait")
        if name == "scroll":
            return ActionResult(ok=True, action="scroll")
        if name == "extract":
            if not self._has_index(action.index):
                return ActionResult(ok=False, action="extract", error=f"bad index: {action.index}")
            value = self._current.extractables.get(action.index, {}).get(action.attr)
            if value is None:
                return ActionResult(ok=False, action="extract", error="nothing to extract")
            return ActionResult(ok=True, action="extract", extracted_value=value)
        return ActionResult(ok=False, action=name, error=f"unsupported action: {name}")

    def _has_index(self, idx: int) -> bool:
        return 0 <= idx < len(self._current.interactables)

    def _update_value(self, idx: int, text: str) -> None:
        old = self._current.interactables[idx]
        self._current.interactables[idx] = old.model_copy(update={"value": text})

    def _maybe_transition(self, kind: str, idx: int) -> None:
        dest = self._transitions.get((kind, idx))
        if dest is not None:
            self._current = dest
            self._pages.setdefault(dest.url, dest)
