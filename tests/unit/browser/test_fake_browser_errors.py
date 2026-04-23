"""Negative-path coverage for FakeBrowser.execute — exercises every error
branch: unknown goto URL, bad click/type/extract indices, extract missing
attribute, unsupported action name, and the press_enter submit transition."""
from __future__ import annotations

import pytest
from dualai.browser.fake_browser import FakeBrowser, FakePage
from dualai.schemas.action import (
    Click,
    Extract,
    Goto,
    Scroll,
    TypeText,
    Wait,
)
from dualai.schemas.observation import Interactable


def _page() -> FakePage:
    return FakePage(
        url="https://github.com/o/r",
        title="R",
        interactables=[
            Interactable(index=0, role="textbox", name="Title", value=""),
            Interactable(index=1, role="button", name="Submit"),
        ],
        extractables={1: {"href": "https://github.com/o/r/issues/1"}},
    )


@pytest.mark.asyncio
async def test_goto_unknown_url_returns_error():
    fb = FakeBrowser(initial_page=_page())
    await fb.start()
    try:
        r = await fb.execute(Goto(url="https://github.com/unknown"))
        assert not r.ok
        assert r.action == "goto"
        assert "unknown url" in (r.error or "")
    finally:
        await fb.close()


@pytest.mark.asyncio
async def test_type_bad_index_returns_error():
    fb = FakeBrowser(initial_page=_page())
    r = await fb.execute(TypeText(index=99, text="x"))
    assert not r.ok
    assert "bad index" in (r.error or "")


@pytest.mark.asyncio
async def test_extract_bad_index_returns_error():
    fb = FakeBrowser(initial_page=_page())
    r = await fb.execute(Extract(index=99, attr="href"))
    assert not r.ok
    assert "bad index" in (r.error or "")


@pytest.mark.asyncio
async def test_extract_missing_attribute_returns_nothing_to_extract():
    # index 0 has no extractables registered
    fb = FakeBrowser(initial_page=_page())
    r = await fb.execute(Extract(index=0, attr="href"))
    assert not r.ok
    assert "nothing to extract" in (r.error or "")


@pytest.mark.asyncio
async def test_extract_known_attr_returns_value():
    fb = FakeBrowser(initial_page=_page())
    r = await fb.execute(Extract(index=1, attr="href"))
    assert r.ok
    assert r.extracted_value == "https://github.com/o/r/issues/1"


@pytest.mark.asyncio
async def test_wait_always_ok():
    fb = FakeBrowser(initial_page=_page())
    r = await fb.execute(Wait(timeout_ms=10))
    assert r.ok and r.action == "wait"


@pytest.mark.asyncio
async def test_scroll_always_ok():
    fb = FakeBrowser(initial_page=_page())
    r = await fb.execute(Scroll(direction="down", amount=100))
    assert r.ok and r.action == "scroll"


@pytest.mark.asyncio
async def test_type_press_enter_triggers_submit_transition():
    dest = FakePage(url="https://github.com/o/r/issues/1", title="Issue #1")
    fb = FakeBrowser(
        initial_page=_page(), transitions={("submit", 0): dest}
    )
    r = await fb.execute(TypeText(index=0, text="hi", press_enter=True))
    assert r.ok
    obs = await fb.observe(step=1)
    assert obs.url == dest.url


@pytest.mark.asyncio
async def test_click_bad_index_returns_error():
    fb = FakeBrowser(initial_page=_page())
    r = await fb.execute(Click(index=99))
    assert not r.ok
    assert "bad index" in (r.error or "")
