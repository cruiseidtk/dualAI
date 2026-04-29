import pytest

from dualai.browser.fake_browser import FakeBrowser, FakePage
from dualai.schemas.action import Click, Extract, Goto, Noop
from dualai.schemas.action import TypeText as Type
from dualai.schemas.observation import Interactable


def _new_issue_page(url="https://x/issues/new") -> FakePage:
    return FakePage(
        url=url,
        title="New Issue",
        interactables=[
            Interactable(index=0, role="textbox", name="Title", value=""),
            Interactable(index=1, role="textbox", name="Comment", value=""),
            Interactable(index=2, role="button", name="Submit new issue"),
        ],
        extractables={2: {"href": "https://x/issues/42"}},
    )


@pytest.mark.asyncio
async def test_observe_returns_initial_page():
    fb = FakeBrowser(initial_page=_new_issue_page())
    await fb.start()
    obs = await fb.observe(step=0)
    assert obs.url.endswith("/issues/new")
    assert len(obs.interactables) == 3


@pytest.mark.asyncio
async def test_type_updates_interactable_value():
    fb = FakeBrowser(initial_page=_new_issue_page())
    await fb.start()
    r = await fb.execute(Type(index=0, text="Bug"))
    assert r.ok
    obs = await fb.observe(step=1)
    assert obs.interactables[0].value == "Bug"


@pytest.mark.asyncio
async def test_click_triggers_transition():
    dest = FakePage(url="https://x/issues/42", title="Issue 42", interactables=[])
    fb = FakeBrowser(
        initial_page=_new_issue_page(),
        transitions={("click", 2): dest},
    )
    await fb.start()
    await fb.execute(Click(index=2))
    obs = await fb.observe(step=1)
    assert obs.url.endswith("/issues/42")


@pytest.mark.asyncio
async def test_extract_returns_value():
    fb = FakeBrowser(initial_page=_new_issue_page())
    await fb.start()
    r = await fb.execute(Extract(index=2, attr="href"))
    assert r.ok
    assert r.extracted_value == "https://x/issues/42"


@pytest.mark.asyncio
async def test_goto_switches_page():
    p1 = _new_issue_page()
    p2 = FakePage(url="https://x/other", title="Other", interactables=[])
    fb = FakeBrowser(initial_page=p1, pages={"https://x/other": p2})
    await fb.start()
    await fb.execute(Goto(url="https://x/other"))
    obs = await fb.observe(step=1)
    assert obs.url == "https://x/other"


@pytest.mark.asyncio
async def test_noop_ok():
    fb = FakeBrowser(initial_page=_new_issue_page())
    await fb.start()
    r = await fb.execute(Noop(reason="re-observe"))
    assert r.ok


@pytest.mark.asyncio
async def test_click_bad_index_errors():
    fb = FakeBrowser(initial_page=_new_issue_page())
    await fb.start()
    r = await fb.execute(Click(index=99))
    assert not r.ok
    assert "index" in (r.error or "").lower()
