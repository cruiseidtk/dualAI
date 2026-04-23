import os
import time

import httpx
import pytest
from dualai.agents.executor import Executor
from dualai.agents.loop import run_loop
from dualai.agents.planner import Planner
from dualai.browser.playwright_driver import PlaywrightDriver
from dualai.llm.anthropic_client import (
    DEFAULT_MODEL_EXECUTOR,
    DEFAULT_MODEL_PLANNER,
    AnthropicLLMClient,
)
from dualai.schemas.task import Constraints, Task


@pytest.mark.e2e
@pytest.mark.asyncio
async def test_open_real_github_issue(e2e_env):
    pat = e2e_env["pat"]
    repo = e2e_env["repo"]
    os.environ["GITHUB_PAT"] = pat

    stamp = int(time.time())
    title = f"e2e-test-{stamp}"
    goal = (
        f"On https://github.com/{repo}/issues, open an issue "
        f"titled '{title}' with body 'automated'."
    )

    driver = PlaywrightDriver(
        headless=True, start_url=f"https://github.com/{repo}"
    )
    planner = Planner(llm=AnthropicLLMClient(model=DEFAULT_MODEL_PLANNER))
    executor = Executor(llm=AnthropicLLMClient(model=DEFAULT_MODEL_EXECUTOR))

    result = await run_loop(
        task=Task(
            goal=goal,
            constraints=Constraints(
                max_steps=20, max_cost_usd=0.50, timeout_sec=180
            ),
        ),
        browser=driver,
        planner=planner,
        executor=executor,
        domain_allowlist={"github.com"},
    )
    assert result.status == "done", f"aborted: {result.reason}"
    issue_url = result.result.issue_url

    owner, name = repo.split("/", 1)
    issue_num = int(issue_url.rstrip("/").rsplit("/", 1)[-1])
    api_url = f"https://api.github.com/repos/{owner}/{name}/issues/{issue_num}"
    async with httpx.AsyncClient(
        headers={
            "Authorization": f"token {pat}",
            "Accept": "application/vnd.github+json",
        }
    ) as c:
        r = await c.get(api_url)
        assert r.status_code == 200, r.text
        assert r.json()["title"] == title
        await c.patch(api_url, json={"state": "closed"})
