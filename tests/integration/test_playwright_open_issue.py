import pytest

from dualai.browser.playwright_driver import PlaywrightDriver
from dualai.schemas.action import Click, Extract, TypeText, Wait


@pytest.mark.integration
@pytest.mark.asyncio
async def test_open_issue_fixture_flow(fixture_server):
    driver = PlaywrightDriver(headless=True, start_url=f"{fixture_server}/issues/new")
    await driver.start()
    try:
        obs = await driver.observe(step=0)
        roles = [i.role for i in obs.interactables]
        assert "textbox" in roles
        assert "button" in roles

        title_idx = next(i.index for i in obs.interactables if i.name == "Title")
        body_idx = next(i.index for i in obs.interactables if i.name == "Comment")
        submit_idx = next(
            i.index for i in obs.interactables if i.role == "button" and "Submit" in i.name
        )

        waited = await driver.execute(Wait(for_="selector", value="input[name='title']"))
        assert waited.ok

        assert (await driver.execute(TypeText(index=title_idx, text="hello"))).ok
        assert (await driver.execute(TypeText(index=body_idx, text="world"))).ok
        assert (await driver.execute(Click(index=submit_idx))).ok

        obs2 = await driver.observe(step=3)
        assert "/issues/42" in obs2.url

        link_idx = next(i.index for i in obs2.interactables if i.role == "link")
        ex = await driver.execute(Extract(index=link_idx, attr="href"))
        assert ex.ok
        assert "/issues/42" in (ex.extracted_value or "")
    finally:
        await driver.close()
