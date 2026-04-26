from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv

from dualai.agents.executor import Executor
from dualai.agents.loop import run_loop
from dualai.agents.planner import Planner
from dualai.agents.split import run_executor_loop, run_planner_loop
from dualai.app_factory import _make_llm, make_tool_host
from dualai.llm.cli_client import BACKENDS as CLI_BACKENDS
from dualai.llm.picker import pick_backend
from dualai.observability.broadcast import EventBroadcaster, TeeBroadcaster
from dualai.observability.control import ControlClient, ControlServer
from dualai.observability.logger import configure_logging
from dualai.observability.watcher import render as render_event
from dualai.observability.watcher import run_watcher
from dualai.schemas.task import Task

WATCH_PORT_FILE = Path("var/dualai.port")
CONTROL_PORT_FILE = Path("var/dualai-control.port")


def _resolve_ssh_alias(host: str) -> str:
    """Resolve an SSH config alias to its real HostName.

    Multi-account git users often configure aliases like:
        Host cruiseidtk.github.com
          HostName github.com
    Without resolving, the alias becomes a fake DNS name when used as https://.
    """
    config = Path.home() / ".ssh" / "config"
    try:
        text = config.read_text()
    except OSError:
        return host

    current_host: str | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, _, val = line.partition(" ")
        key = key.strip().lower()
        val = val.strip()
        if key == "host":
            patterns = val.split()
            current_host = host if host in patterns else None
        elif key == "hostname" and current_host:
            return val
    return host


def _normalize_remote(remote: str) -> str:
    """ssh://user@host/path.git / git@host:path.git / https://host/path.git
    → https://host/path  (resolves SSH aliases via ~/.ssh/config)"""
    remote = remote.strip()
    if remote.startswith("git@"):
        _, rest = remote.split("@", 1)
        host, path = rest.split(":", 1)
        host = _resolve_ssh_alias(host)
        remote = f"https://{host}/{path}"
    elif remote.startswith("ssh://"):
        rest = remote[len("ssh://") :].split("@", 1)[-1]
        host, _, path = rest.partition("/")
        host = _resolve_ssh_alias(host)
        remote = f"https://{host}/{path}"
    if remote.endswith(".git"):
        remote = remote[:-4]
    return remote


def _start_url_from_cwd() -> str:
    """Derive https URL from `git remote get-url origin` at CWD."""
    try:
        out = subprocess.run(
            ["git", "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except FileNotFoundError:
        print("error: git is not installed on PATH", file=sys.stderr)
        raise SystemExit(2) from None
    except subprocess.CalledProcessError:
        print(
            "error: current directory is not a git repo "
            "(or has no 'origin' remote). "
            "dualai derives the target URL from the working directory.",
            file=sys.stderr,
        )
        raise SystemExit(2) from None
    return _normalize_remote(out)


def _read_port_file(path: Path) -> int | None:
    try:
        return int(path.read_text().strip())
    except (OSError, ValueError):
        return None


def _resolve_backend(
    *, role: str, flag: str | None
) -> str | None:
    """Pick the backend for a role, in order of precedence:

    1. Explicit ``--planner`` / ``--executor`` flag.
    2. ``DUALAI_PLANNER_CLI`` / ``DUALAI_EXECUTOR_CLI`` env override.
    3. Interactive picker (detects keys + CLIs, shows menu).

    Returns the backend string, or ``None`` if the user cancelled or
    nothing is usable on this machine.
    """
    if flag:
        return flag
    env = os.environ.get(f"DUALAI_{role.upper()}_CLI")
    if env:
        return env
    return pick_backend(role=role)


async def _read_goal(*, prompt_label: str = "dualai planner") -> str:
    """Prompt the user for a task goal.

    Uses ``asyncio.to_thread`` so the blocking ``input()`` does not stall
    the event loop on platforms without async stdin.
    """
    print(
        f"{prompt_label} — type your goal and press Enter.",
        file=sys.stderr,
    )
    goal = await asyncio.to_thread(input, "goal> ")
    return goal.strip()


def _print_event(event: dict) -> None:
    line = render_event(event)
    if line is not None:
        print(line, file=sys.stderr, flush=True)


async def _run_main(
    *,
    goal: str | None,
    start_url: str | None,
    workdir: Path,
    publish: bool,
    quiet: bool,
    planner_backend: str | None,
    executor_backend: str | None,
) -> int:
    """Single-process variant: planner + executor + tools all in one
    terminal. The split-process commands (`planner` + `executor`) stay
    for power users who want side-by-side observation or cross-machine
    deployment; `run` is the one-line ergonomic path for solo use."""
    configure_logging()

    if goal is None:
        goal = await _read_goal(prompt_label="dualai run")
    if not goal:
        print("error: empty goal", file=sys.stderr)
        return 2

    task = Task(goal=goal, start_url=start_url)
    host = make_tool_host(start_url=start_url, workdir=workdir)
    planner = Planner(
        llm=_make_llm(role="planner", override=planner_backend)
    )
    executor = Executor(
        llm=_make_llm(role="executor", override=executor_backend)
    )

    tcp_broadcaster: EventBroadcaster | None = None
    if publish:
        tcp_broadcaster = EventBroadcaster()
        wport = await tcp_broadcaster.start()
        WATCH_PORT_FILE.parent.mkdir(parents=True, exist_ok=True)
        WATCH_PORT_FILE.write_text(str(wport))
        print(
            f"[watch] listening on 127.0.0.1:{wport} — "
            f"`dualai watch` in another terminal",
            file=sys.stderr,
        )

    # Live local rendering: every published event is pretty-printed to
    # stderr so the user sees planner thoughts + tool outputs as the
    # run progresses. --quiet suppresses this.
    broadcaster = (
        tcp_broadcaster
        if quiet
        else TeeBroadcaster(inner=tcp_broadcaster, sink=_print_event)
    )

    try:
        result = await run_loop(
            task=task,
            browser=host,
            planner=planner,
            executor=executor,
            broadcaster=broadcaster,
        )
        print(
            json.dumps(
                result.model_dump(mode="json"), indent=2, ensure_ascii=False
            )
        )
        return 0 if result.status == "done" else 1
    finally:
        if tcp_broadcaster is not None:
            await tcp_broadcaster.stop()
            with contextlib.suppress(FileNotFoundError):
                WATCH_PORT_FILE.unlink()


async def _executor_main(
    executor_backend: str | None, *, workdir: Path, quiet: bool = False
) -> int:
    configure_logging()

    server = ControlServer()
    port = await server.start()
    CONTROL_PORT_FILE.parent.mkdir(parents=True, exist_ok=True)
    CONTROL_PORT_FILE.write_text(str(port))
    print(
        f"[executor] listening on 127.0.0.1:{port} — "
        f"run `dualai planner` in another terminal",
        file=sys.stderr,
    )
    print(f"[workdir] {workdir.resolve()}", file=sys.stderr)

    executor = Executor(
        llm=_make_llm(role="executor", override=executor_backend)
    )

    def tool_host_factory(start_url: str | None):
        return make_tool_host(start_url=start_url, workdir=workdir)

    # Local-only sink so the executor terminal shows what it received,
    # decided, and reported — matching the planner CLI's verbosity.
    broadcaster = (
        None
        if quiet
        else TeeBroadcaster(inner=None, sink=_print_event)
    )

    try:
        await run_executor_loop(
            executor=executor,
            server=server,
            tool_host_factory=tool_host_factory,
            broadcaster=broadcaster,
        )
        return 0
    finally:
        await server.stop()
        with contextlib.suppress(FileNotFoundError):
            CONTROL_PORT_FILE.unlink()


async def _planner_main(
    *,
    goal: str | None,
    start_url: str | None,
    publish: bool,
    planner_backend: str | None,
    control_port: int,
    quiet: bool = False,
) -> int:
    configure_logging()

    if goal is None:
        goal = await _read_goal()
    if not goal:
        print("error: empty goal", file=sys.stderr)
        return 2

    task = Task(goal=goal, start_url=start_url)
    planner = Planner(
        llm=_make_llm(role="planner", override=planner_backend)
    )

    client = ControlClient()
    try:
        await client.connect(port=control_port)
    except (ConnectionRefusedError, OSError) as e:
        print(
            f"error: cannot reach executor on 127.0.0.1:{control_port}: {e}\n"
            f"       start `dualai executor` in another terminal first.",
            file=sys.stderr,
        )
        return 2

    tcp_broadcaster: EventBroadcaster | None = None
    if publish:
        tcp_broadcaster = EventBroadcaster()
        wport = await tcp_broadcaster.start()
        WATCH_PORT_FILE.parent.mkdir(parents=True, exist_ok=True)
        WATCH_PORT_FILE.write_text(str(wport))
        print(
            f"[watch] listening on 127.0.0.1:{wport} — "
            f"`dualai watch` in another terminal",
            file=sys.stderr,
        )

    # Local rendering on the planner's own terminal in addition to the
    # TCP fanout for `dualai watch` — same pattern as `dualai run`.
    broadcaster = (
        tcp_broadcaster
        if quiet
        else TeeBroadcaster(inner=tcp_broadcaster, sink=_print_event)
    )

    try:
        result = await run_planner_loop(
            task=task,
            planner=planner,
            client=client,
            broadcaster=broadcaster,
        )
        print(
            json.dumps(
                result.model_dump(mode="json"), indent=2, ensure_ascii=False
            )
        )
        return 0 if result.status == "done" else 1
    finally:
        await client.close()
        if tcp_broadcaster is not None:
            await tcp_broadcaster.stop()
            with contextlib.suppress(FileNotFoundError):
                WATCH_PORT_FILE.unlink()


def _resolve_url_arg(*, no_url: bool) -> str | None:
    if no_url:
        print("[url] (none — pure code/shell task)", file=sys.stderr)
        return None
    try:
        url = _start_url_from_cwd()
        print(f"[url] {url}  (from git remote)", file=sys.stderr)
        return url
    except SystemExit:
        print(
            "       (pass --no-url for code/shell-only tasks)",
            file=sys.stderr,
        )
        raise


def _cmd_run(args: argparse.Namespace) -> int:
    start_url = _resolve_url_arg(no_url=args.no_url)
    workdir = Path(args.workdir).resolve() if args.workdir else Path.cwd()
    if not workdir.is_dir():
        print(
            f"error: workdir is not a directory: {workdir}",
            file=sys.stderr,
        )
        return 2
    print(f"[workdir] {workdir}", file=sys.stderr)

    planner_backend = _resolve_backend(role="planner", flag=args.planner)
    if planner_backend is None:
        return 2
    executor_backend = _resolve_backend(role="executor", flag=args.executor)
    if executor_backend is None:
        return 2

    return asyncio.run(
        _run_main(
            goal=args.goal,
            start_url=start_url,
            workdir=workdir,
            publish=not args.no_watch,
            quiet=args.quiet,
            planner_backend=planner_backend,
            executor_backend=executor_backend,
        )
    )


def _cmd_executor(args: argparse.Namespace) -> int:
    backend = _resolve_backend(role="executor", flag=args.executor)
    if backend is None:
        return 2
    workdir = Path(args.workdir).resolve() if args.workdir else Path.cwd()
    if not workdir.is_dir():
        print(
            f"error: workdir is not a directory: {workdir}",
            file=sys.stderr,
        )
        return 2
    return asyncio.run(
        _executor_main(
            executor_backend=backend, workdir=workdir, quiet=args.quiet
        )
    )


def _cmd_planner(args: argparse.Namespace) -> int:
    start_url = _resolve_url_arg(no_url=args.no_url)
    port = args.control_port or _read_port_file(CONTROL_PORT_FILE)
    if port is None:
        print(
            f"error: no executor port (looked in {CONTROL_PORT_FILE}).\n"
            "       start `dualai executor` first, "
            "or pass --control-port explicitly.",
            file=sys.stderr,
        )
        return 2

    backend = _resolve_backend(role="planner", flag=args.planner)
    if backend is None:
        return 2

    return asyncio.run(
        _planner_main(
            goal=args.goal,
            start_url=start_url,
            publish=not args.no_watch,
            planner_backend=backend,
            control_port=port,
            quiet=args.quiet,
        )
    )


def _cmd_doctor(args: argparse.Namespace) -> int:
    """Check that each CLI backend is installed & responds to --version."""
    del args
    import shutil

    checks = [("claude", "claude"), ("codex", "codex"), ("gemini", "gemini")]
    print("dualai doctor — CLI backend availability\n")
    all_ok = True
    for label, exe in checks:
        path = shutil.which(exe)
        if path is None:
            print(f"  {label:10s} ✗ not found on PATH")
            all_ok = False
            continue
        try:
            proc = subprocess.run(
                [exe, "--version"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            ver = (proc.stdout or proc.stderr).strip().splitlines()[:1]
            ver_str = ver[0] if ver else "(no output)"
            print(f"  {label:10s} ✓ {path}  ({ver_str})")
        except (subprocess.TimeoutExpired, OSError) as e:
            print(f"  {label:10s} ⚠ {path}  ({e})")
            all_ok = False
    return 0 if all_ok else 1


def _cmd_watch(args: argparse.Namespace) -> int:
    port = args.port or _read_port_file(WATCH_PORT_FILE)
    if port is None:
        print(
            f"error: no active planner (looked for port in {WATCH_PORT_FILE}).\n"
            "       start one with `dualai planner` first, "
            "or pass --port explicitly.",
            file=sys.stderr,
        )
        return 2
    return asyncio.run(run_watcher(port=port, role=args.role))


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="dualai")
    sub = p.add_subparsers(dest="cmd", required=True)

    backend_choices = ["api", *CLI_BACKENDS]

    run = sub.add_parser(
        "run",
        help=(
            "single-terminal convenience: planner + executor + tools "
            "all in one process (use `planner` + `executor` for the "
            "split-terminal flow instead)"
        ),
    )
    run.add_argument(
        "goal",
        nargs="?",
        default=None,
        help="task goal (omit to be prompted interactively)",
    )
    run.add_argument(
        "--no-watch",
        action="store_true",
        help="disable the live watch broadcaster (suppresses port file)",
    )
    run.add_argument(
        "--quiet",
        action="store_true",
        help=(
            "suppress live event rendering on stderr "
            "(planner thoughts + tool outputs are otherwise printed inline)"
        ),
    )
    run.add_argument(
        "--no-url",
        action="store_true",
        help="skip git-remote URL derivation (pure code/shell task)",
    )
    run.add_argument(
        "--workdir",
        type=str,
        default=None,
        help=(
            "cwd-jail root for shell + filesystem tools "
            "(default: current working directory)"
        ),
    )
    run.add_argument(
        "--planner",
        choices=backend_choices,
        default=None,
        help="planner LLM backend (overrides DUALAI_PLANNER_CLI; default: api)",
    )
    run.add_argument(
        "--executor",
        choices=backend_choices,
        default=None,
        help=(
            "executor LLM backend (overrides DUALAI_EXECUTOR_CLI; default: api)"
        ),
    )
    run.set_defaults(func=_cmd_run)

    planner = sub.add_parser(
        "planner",
        help=(
            "interactive planner terminal (you type the goal here; "
            "executor must already be running)"
        ),
    )
    planner.add_argument(
        "goal",
        nargs="?",
        default=None,
        help="task goal (omit to be prompted interactively)",
    )
    planner.add_argument(
        "--no-watch",
        action="store_true",
        help="disable the live watch broadcaster (suppresses port file)",
    )
    planner.add_argument(
        "--planner",
        choices=backend_choices,
        default=None,
        help="planner LLM backend (overrides DUALAI_PLANNER_CLI; default: api)",
    )
    planner.add_argument(
        "--control-port",
        type=int,
        default=None,
        help=(
            f"override executor control port "
            f"(default: read from {CONTROL_PORT_FILE})"
        ),
    )
    planner.add_argument(
        "--no-url",
        action="store_true",
        help=(
            "skip git-remote URL derivation (use for pure code/shell "
            "tasks; the LLM must `goto` if it later needs a browser)"
        ),
    )
    planner.add_argument(
        "--quiet",
        action="store_true",
        help=(
            "suppress live event rendering on this terminal "
            "(only the final JSON result is printed)"
        ),
    )
    planner.set_defaults(func=_cmd_planner)

    executor = sub.add_parser(
        "executor",
        help=(
            "executor terminal — owns the browser and waits for a planner "
            "to connect"
        ),
    )
    executor.add_argument(
        "--executor",
        choices=backend_choices,
        default=None,
        help=(
            "executor LLM backend (overrides DUALAI_EXECUTOR_CLI; default: api)"
        ),
    )
    executor.add_argument(
        "--workdir",
        type=str,
        default=None,
        help=(
            "cwd-jail root for shell + filesystem tools "
            "(default: current working directory)"
        ),
    )
    executor.add_argument(
        "--quiet",
        action="store_true",
        help="suppress live event rendering on this terminal",
    )
    executor.set_defaults(func=_cmd_executor)

    watch = sub.add_parser(
        "watch", help="attach to a running planner (yet another terminal)"
    )
    watch.add_argument(
        "--role",
        choices=["planner", "executor"],
        default=None,
        help="filter events to a single agent (default: show all)",
    )
    watch.add_argument(
        "--port",
        type=int,
        default=None,
        help=f"override port (default: read from {WATCH_PORT_FILE})",
    )
    watch.set_defaults(func=_cmd_watch)

    doctor = sub.add_parser(
        "doctor",
        help="check that CLI backends (claude/codex/gemini) are installed",
    )
    doctor.set_defaults(func=_cmd_doctor)

    return p


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = _build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
