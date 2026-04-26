"""ToolHost Protocol + Router.

The Router is the single object the executor loop talks to. It owns one
or more concrete tools (browser / shell / filesystem) and dispatches
each Action to whichever tool declared support for it via its
``handles`` set. The router also exposes ``observe()`` so the executor
loop can build the next Observation independent of which tools are
currently active.
"""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from dualai.schemas.action import Action
from dualai.schemas.action import ActionResult as AR
from dualai.schemas.observation import Observation


@runtime_checkable
class ToolHost(Protocol):
    """Lowest common denominator for browser / shell / filesystem tools."""

    handles: frozenset[str]

    async def execute(self, action: Action) -> AR: ...
    async def close(self) -> None: ...


@runtime_checkable
class BrowserHost(ToolHost, Protocol):
    """Tool that also produces page-state observations."""

    async def observe(self, *, step: int) -> Observation: ...


class Router:
    """Multi-tool host. Dispatches each action to the registered tool
    whose ``handles`` set contains the action discriminator.

    Exactly one of the registered tools may also implement ``BrowserHost``;
    its ``observe()`` is used to build observations. If none does, every
    observation returned is an empty placeholder.
    """

    def __init__(self, *, tools: list[ToolHost]) -> None:
        self._tools = list(tools)
        self._dispatch: dict[str, ToolHost] = {}
        self._browser: BrowserHost | None = None
        for t in self._tools:
            for name in t.handles:
                if name in self._dispatch:
                    raise ValueError(
                        f"two tools both handle action {name!r}: "
                        f"{type(t).__name__} and "
                        f"{type(self._dispatch[name]).__name__}"
                    )
                self._dispatch[name] = t
            if isinstance(t, BrowserHost):
                if self._browser is not None:
                    raise ValueError(
                        "more than one BrowserHost registered with Router"
                    )
                self._browser = t

    async def execute(self, action: Action) -> AR:
        if action.action == "noop":
            return AR(ok=True, action="noop")
        tool = self._dispatch.get(action.action)
        if tool is None:
            return AR(
                ok=False,
                action=action.action,
                error=f"no tool registered for action {action.action!r}",
            )
        return await tool.execute(action)

    async def observe(self, *, step: int) -> Observation:
        if self._browser is None:
            return Observation(step=step, url="", title="")
        return await self._browser.observe(step=step)

    async def start(self) -> None:
        """No-op. Tools start lazily; nothing to do up-front."""
        return None

    async def close(self) -> None:
        for t in self._tools:
            try:
                await t.close()
            except Exception:  # noqa: BLE001
                pass
