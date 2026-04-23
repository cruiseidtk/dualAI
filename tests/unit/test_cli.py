import pytest
from dualai import cli


def test_cli_help_exits_zero(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "goal" in out
    assert "dualai" in out


def test_cli_missing_goal_exits_nonzero():
    with pytest.raises(SystemExit) as exc:
        cli.main([])
    assert exc.value.code != 0


def test_cli_returns_nonzero_when_loop_aborts(monkeypatch, capsys):
    async def fake_run_loop(**kwargs):
        from dualai.schemas.result import RunResult

        return RunResult(status="aborted", reason="domain_denied", steps=1)

    def fake_builder(task):
        from dualai.agents.executor import Executor
        from dualai.agents.planner import Planner
        from dualai.api.dependencies import AgentBundle
        from dualai.browser.fake_browser import FakeBrowser, FakePage
        from dualai.llm.fake_client import FakeLLMClient

        return AgentBundle(
            browser=FakeBrowser(initial_page=FakePage(url="https://github.com")),
            planner=Planner(llm=FakeLLMClient([])),
            executor=Executor(llm=FakeLLMClient([])),
            domain_allowlist={"github.com"},
        )

    monkeypatch.setattr(cli, "run_loop", fake_run_loop)
    monkeypatch.setattr(cli, "_production_builder", fake_builder)
    rc = cli.main(["do something"])
    assert rc == 1
    out = capsys.readouterr().out
    assert "aborted" in out
    assert "domain_denied" in out


def test_cli_run_invokes_loop_and_returns_status(monkeypatch, capsys):
    captured = {}

    async def fake_run_loop(**kwargs):
        captured["task"] = kwargs["task"]
        from dualai.schemas.planner import PlannerResult
        from dualai.schemas.result import RunResult

        return RunResult(
            status="done",
            result=PlannerResult(issue_url="https://github.com/o/r/issues/1"),
            steps=2,
        )

    def fake_builder(task):
        from dualai.agents.executor import Executor
        from dualai.agents.planner import Planner
        from dualai.api.dependencies import AgentBundle
        from dualai.browser.fake_browser import FakeBrowser, FakePage
        from dualai.llm.fake_client import FakeLLMClient

        return AgentBundle(
            browser=FakeBrowser(initial_page=FakePage(url="https://github.com")),
            planner=Planner(llm=FakeLLMClient([])),
            executor=Executor(llm=FakeLLMClient([])),
            domain_allowlist={"github.com"},
        )

    monkeypatch.setattr(cli, "run_loop", fake_run_loop)
    monkeypatch.setattr(cli, "_production_builder", fake_builder)
    rc = cli.main(["open an issue"])
    assert rc == 0
    assert captured["task"].goal == "open an issue"
    assert "done" in capsys.readouterr().out
