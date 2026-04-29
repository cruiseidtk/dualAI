"""End-to-end mocked test for a *pure code/shell* task.

No browser involved. The Executor reads a file, edits it, runs `bash`
to verify, then the Planner declares done. Exercises the full
ToolHost router (Browser+Shell+Filesystem) end-to-end through the
split-process protocol — proving Chromium never starts when the LLM
doesn't ask for it.
"""

import asyncio

import pytest

from dualai.agents.executor import Executor
from dualai.agents.planner import Planner
from dualai.agents.split import run_executor_loop, run_planner_loop
from dualai.browser.fake_browser import FakeBrowser, FakePage
from dualai.llm.fake_client import FakeLLMClient, Scripted
from dualai.observability.control import ControlClient, ControlServer
from dualai.schemas.planner import PlannerDecision
from dualai.schemas.task import Task
from dualai.tools.browser import BrowserTool
from dualai.tools.filesystem import FilesystemTool
from dualai.tools.host import Router
from dualai.tools.shell import ShellTool


@pytest.mark.e2e_mocked
@pytest.mark.asyncio
async def test_pure_code_task_no_browser(tmp_path):
    # ── set up a fake project to operate on ──────────────────────────
    (tmp_path / "greeting.py").write_text("def greet():\n    return 'hello'\n")

    # browser is provided to the router but should never be started,
    # because the LLM never emits a browser action.
    fake_browser = FakeBrowser(initial_page=FakePage(url="https://example.com"))
    browser_tool = BrowserTool(driver=fake_browser)
    host = Router(
        tools=[
            browser_tool,
            ShellTool(workdir=tmp_path),
            FilesystemTool(workdir=tmp_path),
        ]
    )

    # ── scripts ──────────────────────────────────────────────────────
    planner_script = [
        Scripted(
            PlannerDecision,
            {
                "thought": "list project",
                "next_goal": "list the project root",
                "done": False,
            },
        ),
        Scripted(
            PlannerDecision,
            {
                "thought": "read greeting",
                "next_goal": "read greeting.py",
                "done": False,
            },
        ),
        Scripted(
            PlannerDecision,
            {
                "thought": "patch",
                "next_goal": "change 'hello' to 'world'",
                "done": False,
            },
        ),
        Scripted(
            PlannerDecision,
            {
                "thought": "verify",
                "next_goal": "grep for 'world' in greeting.py",
                "done": False,
            },
        ),
        Scripted(
            PlannerDecision,
            {
                "thought": "done — patch applied and verified",
                "done": True,
                "result": {"issue_url": "https://example.com/done"},
            },
        ),
    ]
    executor_script = [
        Scripted(Executor.SCHEMA, {"action_payload": {"action": "list_dir", "path": "."}}),
        Scripted(
            Executor.SCHEMA,
            {"action_payload": {"action": "read_file", "path": "greeting.py"}},
        ),
        Scripted(
            Executor.SCHEMA,
            {
                "action_payload": {
                    "action": "edit_file",
                    "path": "greeting.py",
                    "old_string": "'hello'",
                    "new_string": "'world'",
                }
            },
        ),
        Scripted(
            Executor.SCHEMA,
            {
                "action_payload": {
                    "action": "bash",
                    "command": "grep -c world greeting.py",
                }
            },
        ),
    ]

    # ── connect planner ↔ executor ──────────────────────────────────
    server = ControlServer()
    port = await server.start()
    client = ControlClient()
    await client.connect(port=port)
    await server.wait_for_planner(timeout=1.0)

    planner = Planner(llm=FakeLLMClient(planner_script))
    executor = Executor(llm=FakeLLMClient(executor_script))

    def tool_host_factory(_url):
        return host

    exec_task = asyncio.create_task(
        run_executor_loop(
            executor=executor,
            server=server,
            tool_host_factory=tool_host_factory,
        )
    )
    try:
        result = await asyncio.wait_for(
            run_planner_loop(
                task=Task(
                    goal="patch greet() to return 'world'",
                    start_url=None,  # ← pure code task, no URL
                ),
                planner=planner,
                client=client,
            ),
            timeout=3.0,
        )
        await asyncio.wait_for(exec_task, timeout=1.0)
    finally:
        await client.close()
        await server.stop()

    assert result.status == "done", result.reason
    assert result.steps == 4
    # Patch landed on disk
    assert "'world'" in (tmp_path / "greeting.py").read_text()
    # Browser tool was never started
    assert browser_tool._started is False
    # Tool outputs ring carried meaningful planner-visible context
    assert result.final_observation is not None
    actions = [t.action for t in result.final_observation.tool_outputs]
    # last 3 fit in the ring
    assert "bash" in actions
    assert "edit_file" in actions
