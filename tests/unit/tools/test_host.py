import pytest

from dualai.browser.fake_browser import FakeBrowser, FakePage
from dualai.schemas.action import Bash, Click, Goto, Noop, ReadFile
from dualai.tools.browser import BrowserTool
from dualai.tools.filesystem import FilesystemTool
from dualai.tools.host import Router
from dualai.tools.shell import ShellTool


def _browser_tool() -> BrowserTool:
    return BrowserTool(
        driver=FakeBrowser(initial_page=FakePage(url="https://example.com"))
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_router_dispatches_to_correct_tool(tmp_path):
    bt = _browser_tool()
    router = Router(
        tools=[bt, ShellTool(workdir=tmp_path), FilesystemTool(workdir=tmp_path)]
    )

    (tmp_path / "x.txt").write_text("hi")
    r = await router.execute(ReadFile(path="x.txt"))
    assert r.ok is True and r.text == "hi"

    r = await router.execute(Bash(command="echo hello"))
    assert r.ok is True and "hello" in r.text


@pytest.mark.unit
@pytest.mark.asyncio
async def test_router_noop_short_circuits():
    router = Router(tools=[])
    r = await router.execute(Noop(reason="re-observe"))
    assert r.ok is True and r.action == "noop"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_router_no_handler_returns_error():
    router = Router(tools=[])
    r = await router.execute(Click(index=0))
    assert r.ok is False
    assert "no tool registered" in r.error


@pytest.mark.unit
def test_router_rejects_overlapping_handles(tmp_path):
    a = ShellTool(workdir=tmp_path)
    b = ShellTool(workdir=tmp_path)
    with pytest.raises(ValueError, match="both handle"):
        Router(tools=[a, b])


@pytest.mark.unit
@pytest.mark.asyncio
async def test_browser_tool_starts_lazily(tmp_path):
    fb = FakeBrowser(initial_page=FakePage(url="https://example.com"))
    bt = BrowserTool(driver=fb)
    router = Router(tools=[bt, ShellTool(workdir=tmp_path)])

    # observe before any browser action → empty placeholder
    obs0 = await router.observe(step=0)
    assert obs0.url == ""
    assert "not yet started" in obs0.title

    # a non-browser action does NOT start the browser
    await router.execute(Bash(command="true"))
    assert bt._started is False

    # a browser action starts it
    await router.execute(Goto(url="https://example.com"))
    assert bt._started is True
    obs1 = await router.observe(step=1)
    assert obs1.url == "https://example.com"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_router_close_propagates(tmp_path):
    fb = FakeBrowser(initial_page=FakePage(url="https://example.com"))
    bt = BrowserTool(driver=fb)
    router = Router(tools=[bt])
    await router.execute(Goto(url="https://example.com"))
    assert bt._started is True
    await router.close()
    assert bt._started is False
