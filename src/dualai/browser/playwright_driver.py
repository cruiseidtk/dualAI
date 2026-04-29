from __future__ import annotations

from typing import Any

from playwright.async_api import Browser, BrowserContext, Locator, Page, async_playwright

from dualai.browser.indexer import build_index
from dualai.browser.session import storage_state_path
from dualai.schemas.action import Action, ActionResult
from dualai.schemas.observation import Observation


class PlaywrightDriver:
    def __init__(
        self,
        *,
        start_url: str,
        headless: bool = True,
        slow_mo: int = 0,
    ) -> None:
        self._headless = headless
        self._start_url = start_url
        self._slow_mo = slow_mo
        self._pw = None
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None
        self._page: Page | None = None
        self._raw_nodes: list[dict[str, Any]] = []

    async def start(self) -> None:
        self._pw = await async_playwright().start()
        self._browser = await self._pw.chromium.launch(
            headless=self._headless, slow_mo=self._slow_mo
        )
        storage = storage_state_path()
        ctx_kwargs: dict[str, Any] = {}
        if storage:
            ctx_kwargs["storage_state"] = str(storage)
        self._context = await self._browser.new_context(**ctx_kwargs)
        self._page = await self._context.new_page()
        await self._page.goto(self._start_url)

    async def close(self) -> None:
        if self._context:
            await self._context.close()
        if self._browser:
            await self._browser.close()
        if self._pw:
            await self._pw.stop()

    async def observe(self, *, step: int) -> Observation:
        assert self._page is not None
        snapshot = await self._page.accessibility.snapshot(interesting_only=True)
        interactables, raw = build_index(snapshot or {})
        self._raw_nodes = raw
        return Observation(
            step=step,
            url=self._page.url,
            title=await self._page.title(),
            aria_snapshot=_compact_snapshot(snapshot),
            interactables=interactables,
            last_action_result=None,
            errors=[],
        )

    async def execute(self, action: Action) -> ActionResult:
        assert self._page is not None
        try:
            name = action.action
            if name == "goto":
                await self._page.goto(action.url)
                return ActionResult(ok=True, action="goto")
            if name == "noop":
                return ActionResult(ok=True, action="noop")
            if name == "wait":
                if action.for_ == "selector":
                    if not action.value:
                        return ActionResult(
                            ok=False,
                            action="wait",
                            error="selector wait requires value",
                        )
                    await self._page.wait_for_selector(action.value, timeout=action.timeout_ms)
                else:
                    await self._page.wait_for_load_state("load", timeout=action.timeout_ms)
                return ActionResult(ok=True, action="wait")
            if name == "scroll":
                delta = action.amount if action.direction == "down" else -action.amount
                await self._page.mouse.wheel(0, delta)
                return ActionResult(ok=True, action="scroll")
            loc = self._locator_for(action.index)
            if loc is None:
                return ActionResult(
                    ok=False,
                    action=name,
                    error=f"no locator for index {action.index}",
                )
            if name == "click":
                await loc.click()
                return ActionResult(ok=True, action="click")
            if name == "type":
                await loc.fill(action.text)
                if action.press_enter:
                    await loc.press("Enter")
                return ActionResult(ok=True, action="type")
            if name == "extract":
                value = await loc.get_attribute(action.attr)
                return ActionResult(ok=True, action="extract", extracted_value=value)
            return ActionResult(ok=False, action=name, error=f"unsupported: {name}")
        except Exception as exc:
            return ActionResult(ok=False, action=action.action, error=str(exc))

    def _locator_for(self, index: int) -> Locator | None:
        if not (0 <= index < len(self._raw_nodes)):
            return None
        node = self._raw_nodes[index]
        role = node.get("role", "")
        name = node.get("name", "") or ""
        assert self._page is not None
        return self._page.get_by_role(role, name=name) if name else self._page.get_by_role(role)


def _compact_snapshot(tree: dict[str, Any] | None, depth: int = 4) -> str:
    if tree is None:
        return ""
    lines: list[str] = []

    def walk(n: dict[str, Any], d: int) -> None:
        if d > depth:
            return
        role = n.get("role", "")
        name = (n.get("name") or "").replace("\n", " ").strip()[:80]
        lines.append(f"{'  '*d}{role} {name!r}".rstrip())
        for c in n.get("children") or []:
            walk(c, d + 1)

    walk(tree, 0)
    return "\n".join(lines)
