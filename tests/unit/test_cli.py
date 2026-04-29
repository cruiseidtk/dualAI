import subprocess
from types import SimpleNamespace

import pytest

from dualai import cli


def test_cli_help_exits_zero(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "dualai" in out
    assert "planner" in out
    assert "executor" in out
    assert "watch" in out


def test_cli_planner_help_shows_goal(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["planner", "--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "goal" in out
    assert "--url" not in out


def test_cli_executor_help(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["executor", "--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "executor" in out
    assert "--executor" in out
    assert "--port" in out
    assert "--quiet" in out


def test_cli_no_args_exits_nonzero():
    with pytest.raises(SystemExit) as exc:
        cli.main([])
    assert exc.value.code != 0


def test_cli_help_shows_run_subcommand(capsys):
    """`dualai run` is the single-terminal convenience path."""
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    out = capsys.readouterr().out
    assert "run" in out


def test_normalize_remote_cases(monkeypatch):
    monkeypatch.setattr(cli, "_resolve_ssh_alias", lambda h: h)

    assert cli._normalize_remote("git@github.com:me/repo.git") == "https://github.com/me/repo"
    assert cli._normalize_remote("https://github.com/me/repo.git") == "https://github.com/me/repo"
    assert cli._normalize_remote("https://github.com/me/repo") == "https://github.com/me/repo"
    assert (
        cli._normalize_remote("ssh://git@gitlab.com/org/repo.git") == "https://gitlab.com/org/repo"
    )


def test_normalize_remote_resolves_ssh_alias(monkeypatch):
    """Multi-account SSH alias `cruiseidtk.github.com` → real host `github.com`."""
    monkeypatch.setattr(
        cli,
        "_resolve_ssh_alias",
        lambda h: "github.com" if h == "cruiseidtk.github.com" else h,
    )
    assert (
        cli._normalize_remote("git@cruiseidtk.github.com:cruiseidtk/pretext.git")
        == "https://github.com/cruiseidtk/pretext"
    )


def test_resolve_ssh_alias_reads_config(tmp_path, monkeypatch):
    config = tmp_path / ".ssh" / "config"
    config.parent.mkdir()
    config.write_text(
        "# personal account\n"
        "Host me.github.com\n"
        "  HostName github.com\n"
        "  User git\n"
        "\n"
        "Host work.github.com\n"
        "  HostName github.com\n"
    )
    monkeypatch.setattr(cli.Path, "home", lambda: tmp_path)

    assert cli._resolve_ssh_alias("me.github.com") == "github.com"
    assert cli._resolve_ssh_alias("work.github.com") == "github.com"
    assert cli._resolve_ssh_alias("not-aliased.com") == "not-aliased.com"


def test_resolve_ssh_alias_missing_config_returns_input(tmp_path, monkeypatch):
    monkeypatch.setattr(cli.Path, "home", lambda: tmp_path)
    assert cli._resolve_ssh_alias("anything.example.com") == "anything.example.com"


def _stub_git_remote(monkeypatch, url: str) -> None:
    def fake_run(argv, **kwargs):
        if argv[:3] == ["git", "remote", "get-url"]:
            return SimpleNamespace(stdout=url + "\n")
        raise AssertionError(f"unexpected subprocess.run: {argv}")

    monkeypatch.setattr(cli.subprocess, "run", fake_run)


def _stub_planner_main(monkeypatch, captured: dict, *, status: str = "done"):
    async def fake_planner_main(**kwargs):
        captured.update(kwargs)
        return 0 if status == "done" else 1

    monkeypatch.setattr(cli, "_planner_main", fake_planner_main)
    # Default: bypass interactive picker when tests don't supply --planner.
    monkeypatch.setattr(cli, "pick_backend", lambda *, role: "api")


def test_cli_planner_uses_git_remote_as_start_url(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "var").mkdir()
    (tmp_path / "var" / "dualai-control.port").write_text("12345")
    _stub_git_remote(monkeypatch, "git@github.com:me/repo.git")

    captured: dict = {}
    _stub_planner_main(monkeypatch, captured)
    rc = cli.main(["planner", "open issue", "--no-watch"])
    assert rc == 0
    assert captured["start_url"] == "https://github.com/me/repo"
    assert captured["goal"] == "open issue"
    assert captured["control_port"] == 12345


def test_cli_planner_errors_when_not_in_git_repo(monkeypatch, capsys):
    def fake_run(argv, **kwargs):
        raise subprocess.CalledProcessError(128, argv)

    monkeypatch.setattr(cli.subprocess, "run", fake_run)
    with pytest.raises(SystemExit) as exc:
        cli.main(["planner", "goal", "--no-watch"])
    assert exc.value.code != 0
    err = capsys.readouterr().err
    assert "not a git repo" in err


def test_cli_planner_errors_when_git_not_installed(monkeypatch, capsys):
    def fake_run(argv, **kwargs):
        raise FileNotFoundError("git")

    monkeypatch.setattr(cli.subprocess, "run", fake_run)
    with pytest.raises(SystemExit) as exc:
        cli.main(["planner", "goal", "--no-watch"])
    assert exc.value.code != 0
    assert "git is not installed" in capsys.readouterr().err


def test_cli_planner_errors_without_control_port_file(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    _stub_git_remote(monkeypatch, "https://github.com/me/repo")
    rc = cli.main(["planner", "goal", "--no-watch"])
    assert rc != 0
    err = capsys.readouterr().err.lower()
    assert "no executor port" in err


def test_cli_watch_without_port_file_errors(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    rc = cli.main(["watch"])
    assert rc != 0
    assert "no active planner" in capsys.readouterr().err.lower()


def test_cli_doctor_reports_missing_and_present(monkeypatch, capsys):
    import shutil

    def fake_which(name):
        return "/fake/bin/" + name if name == "claude" else None

    monkeypatch.setattr(shutil, "which", fake_which)

    def fake_run(argv, **kwargs):
        return SimpleNamespace(stdout="claude 1.2.3\n", stderr="")

    monkeypatch.setattr(cli.subprocess, "run", fake_run)
    rc = cli.main(["doctor"])
    out = capsys.readouterr().out
    assert "claude" in out
    assert "codex" in out
    assert "gemini" in out
    assert "not found" in out
    assert rc != 0


def test_cli_planner_accepts_backend_flag(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "var").mkdir()
    (tmp_path / "var" / "dualai-control.port").write_text("9000")
    _stub_git_remote(monkeypatch, "https://github.com/me/repo")

    captured: dict = {}
    _stub_planner_main(monkeypatch, captured)
    rc = cli.main(["planner", "goal", "--planner", "claude", "--no-watch"])
    assert rc == 0
    assert captured["planner_backend"] == "claude"


def test_cli_planner_renders_split_events_locally(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)

    class FakeControlClient:
        async def connect(self, *, port):
            pass

        async def close(self):
            pass

    async def fake_run_planner_loop(**kwargs):
        await kwargs["broadcaster"].publish(
            {
                "type": "planner",
                "step": 0,
                "thought": "think",
                "next_goal": "click submit",
                "done": False,
            }
        )
        await kwargs["broadcaster"].publish(
            {
                "type": "executor",
                "step": 0,
                "action": {"action": "click", "index": 0},
            }
        )
        await kwargs["broadcaster"].publish({"type": "action_result", "step": 1, "ok": True})
        return SimpleNamespace(
            status="done",
            model_dump=lambda mode: {"status": "done"},
        )

    monkeypatch.setattr(cli, "ControlClient", FakeControlClient)
    monkeypatch.setattr(cli, "_make_llm", lambda *, role, override: object())
    monkeypatch.setattr(cli, "run_planner_loop", fake_run_planner_loop)

    rc = cli.main(
        [
            "planner",
            "goal",
            "--no-url",
            "--no-watch",
            "--planner",
            "api",
            "--control-port",
            "12000",
        ]
    )

    assert rc == 0
    err = capsys.readouterr().err
    assert "planner" in err
    assert "executor" in err
    assert "ok" in err


def test_cli_executor_accepts_backend_flag(monkeypatch):
    captured: dict = {}

    async def fake_executor_main(executor_backend, *, workdir, control_port=None, quiet=False):
        captured["executor_backend"] = executor_backend
        captured["workdir"] = workdir
        captured["control_port"] = control_port
        captured["quiet"] = quiet
        return 0

    monkeypatch.setattr(cli, "_executor_main", fake_executor_main)
    rc = cli.main(["executor", "--executor", "gemini"])
    assert rc == 0
    assert captured["executor_backend"] == "gemini"
    assert captured["control_port"] is None
    assert captured["quiet"] is False


def test_cli_executor_accepts_port_flag(monkeypatch):
    captured: dict = {}

    async def fake_executor_main(executor_backend, *, workdir, control_port=None, quiet=False):
        captured["control_port"] = control_port
        captured["quiet"] = quiet
        return 0

    monkeypatch.setattr(cli, "_executor_main", fake_executor_main)
    rc = cli.main(["executor", "--executor", "api", "--port", "12000", "--quiet"])
    assert rc == 0
    assert captured["control_port"] == 12000
    assert captured["quiet"] is True


def test_cli_executor_invokes_picker_when_no_flag(monkeypatch):
    """No --executor flag and no DUALAI_EXECUTOR_CLI env → picker runs."""
    monkeypatch.delenv("DUALAI_EXECUTOR_CLI", raising=False)
    monkeypatch.setattr(cli, "pick_backend", lambda *, role: "claude")

    captured: dict = {}

    async def fake_executor_main(executor_backend, *, workdir, control_port=None, quiet=False):
        captured["executor_backend"] = executor_backend
        captured["workdir"] = workdir
        captured["control_port"] = control_port
        return 0

    monkeypatch.setattr(cli, "_executor_main", fake_executor_main)
    rc = cli.main(["executor"])
    assert rc == 0
    assert captured["executor_backend"] == "claude"


def test_cli_executor_workdir_flag(tmp_path, monkeypatch):
    """--workdir is resolved + passed through."""
    monkeypatch.setattr(cli, "pick_backend", lambda *, role: "api")

    captured: dict = {}

    async def fake_executor_main(executor_backend, *, workdir, control_port=None, quiet=False):
        captured["workdir"] = workdir
        captured["control_port"] = control_port
        return 0

    monkeypatch.setattr(cli, "_executor_main", fake_executor_main)
    rc = cli.main(["executor", "--workdir", str(tmp_path)])
    assert rc == 0
    assert captured["workdir"] == tmp_path.resolve()


def test_cli_executor_workdir_must_exist(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "pick_backend", lambda *, role: "api")
    rc = cli.main(["executor", "--workdir", str(tmp_path / "nope")])
    assert rc != 0
    assert "not a directory" in capsys.readouterr().err


def _stub_run_main(monkeypatch, captured: dict, *, status: str = "done"):
    async def fake(**kwargs):
        captured.update(kwargs)
        return 0 if status == "done" else 1

    monkeypatch.setattr(cli, "_run_main", fake)
    monkeypatch.setattr(cli, "pick_backend", lambda *, role: "api")


def test_cli_run_uses_git_remote_for_url(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _stub_git_remote(monkeypatch, "git@github.com:me/repo.git")

    captured: dict = {}
    _stub_run_main(monkeypatch, captured)
    rc = cli.main(["run", "do something", "--no-watch"])
    assert rc == 0
    assert captured["start_url"] == "https://github.com/me/repo"
    assert captured["goal"] == "do something"
    assert captured["workdir"] == tmp_path.resolve()


def test_cli_run_no_url_for_code_tasks(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    captured: dict = {}
    _stub_run_main(monkeypatch, captured)
    rc = cli.main(["run", "summarise README", "--no-url", "--no-watch"])
    assert rc == 0
    assert captured["start_url"] is None


def test_cli_run_workdir_flag(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    captured: dict = {}
    _stub_run_main(monkeypatch, captured)
    rc = cli.main(
        [
            "run",
            "x",
            "--no-url",
            "--no-watch",
            "--workdir",
            str(project),
        ]
    )
    assert rc == 0
    assert captured["workdir"] == project.resolve()


def test_cli_run_workdir_must_exist(tmp_path, monkeypatch, capsys):
    captured: dict = {}
    _stub_run_main(monkeypatch, captured)
    rc = cli.main(
        [
            "run",
            "x",
            "--no-url",
            "--no-watch",
            "--workdir",
            str(tmp_path / "nope"),
        ]
    )
    assert rc != 0
    assert "not a directory" in capsys.readouterr().err


def test_cli_run_quiet_flag_passed_through(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    captured: dict = {}
    _stub_run_main(monkeypatch, captured)
    rc = cli.main(["run", "x", "--no-url", "--no-watch", "--quiet"])
    assert rc == 0
    assert captured["quiet"] is True


def test_cli_run_default_is_live_not_quiet(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    captured: dict = {}
    _stub_run_main(monkeypatch, captured)
    rc = cli.main(["run", "x", "--no-url", "--no-watch"])
    assert rc == 0
    assert captured["quiet"] is False


def test_cli_run_independent_planner_executor_backends(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    captured: dict = {}
    _stub_run_main(monkeypatch, captured)
    rc = cli.main(
        [
            "run",
            "x",
            "--no-url",
            "--no-watch",
            "--planner",
            "claude",
            "--executor",
            "gemini",
        ]
    )
    assert rc == 0
    assert captured["planner_backend"] == "claude"
    assert captured["executor_backend"] == "gemini"


def test_cli_planner_no_url_skips_git(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "var").mkdir()
    (tmp_path / "var" / "dualai-control.port").write_text("9000")

    captured: dict = {}
    _stub_planner_main(monkeypatch, captured)
    rc = cli.main(["planner", "goal", "--no-url", "--no-watch"])
    assert rc == 0
    assert captured["start_url"] is None


def test_cli_executor_picker_cancel_returns_nonzero(monkeypatch):
    monkeypatch.delenv("DUALAI_EXECUTOR_CLI", raising=False)
    monkeypatch.setattr(cli, "pick_backend", lambda *, role: None)
    rc = cli.main(["executor"])
    assert rc != 0


def test_cli_planner_invokes_picker_when_no_flag(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "var").mkdir()
    (tmp_path / "var" / "dualai-control.port").write_text("9000")
    _stub_git_remote(monkeypatch, "https://github.com/me/repo")
    monkeypatch.delenv("DUALAI_PLANNER_CLI", raising=False)

    captured: dict = {}
    _stub_planner_main(monkeypatch, captured)
    monkeypatch.setattr(cli, "pick_backend", lambda *, role: "gemini")
    rc = cli.main(["planner", "goal", "--no-watch"])
    assert rc == 0
    assert captured["planner_backend"] == "gemini"


def test_cli_planner_env_overrides_picker(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "var").mkdir()
    (tmp_path / "var" / "dualai-control.port").write_text("9000")
    _stub_git_remote(monkeypatch, "https://github.com/me/repo")
    monkeypatch.setenv("DUALAI_PLANNER_CLI", "codex")

    captured: dict = {}
    _stub_planner_main(monkeypatch, captured)

    def boom(*, role):
        raise AssertionError("picker should not run when env is set")

    monkeypatch.setattr(cli, "pick_backend", boom)
    rc = cli.main(["planner", "goal", "--no-watch"])
    assert rc == 0
    assert captured["planner_backend"] == "codex"
