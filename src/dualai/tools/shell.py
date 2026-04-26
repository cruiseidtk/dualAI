"""ShellTool — runs `bash -c <command>` with cwd jail, output cap, and timeout.

The cwd jail only constrains the *initial* cwd of the subprocess. Once
inside the shell the user can `cd /etc` if they want; that's accepted
behaviour (consistent with running bash interactively in the workdir).

Output cap: stdout and stderr are merged and truncated to
``MAX_OUTPUT_BYTES``. ``truncated=True`` is reported on the
``ActionResult`` so the LLM can decide whether to re-run with a more
specific filter.

Timeout: the LLM picks ``timeout_sec`` per call (capped by the schema
at 600 s). On timeout we send SIGTERM, wait 2 s, then SIGKILL.
"""
from __future__ import annotations

import asyncio
import os
import signal
from pathlib import Path

from dualai.schemas.action import Action, Bash
from dualai.schemas.action import ActionResult as AR

MAX_OUTPUT_BYTES = 8 * 1024
GRACE_BEFORE_KILL = 2.0


class ShellTool:
    handles = frozenset({"bash"})

    def __init__(self, *, workdir: Path) -> None:
        self._workdir = workdir.resolve()

    async def execute(self, action: Action) -> AR:
        if not isinstance(action, Bash):
            return AR(
                ok=False,
                action=action.action,
                error=f"ShellTool cannot execute {action.action!r}",
            )
        return await self._run_bash(action)

    async def close(self) -> None:
        return None

    async def _run_bash(self, action: Bash) -> AR:
        try:
            proc = await asyncio.create_subprocess_exec(
                "bash",
                "-c",
                action.command,
                cwd=str(self._workdir),
                env=_minimal_env(),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        except (FileNotFoundError, OSError) as e:
            return AR(ok=False, action="bash", error=f"failed to spawn bash: {e}")

        try:
            stdout, _ = await asyncio.wait_for(
                proc.communicate(), timeout=action.timeout_sec
            )
        except asyncio.TimeoutError:
            await _terminate(proc)
            return AR(
                ok=False,
                action="bash",
                error=f"timeout after {action.timeout_sec}s",
                exit_code=proc.returncode,
                truncated=True,
            )

        text, truncated = _truncate(stdout or b"")
        return AR(
            ok=proc.returncode == 0,
            action="bash",
            error=None if proc.returncode == 0 else f"exit {proc.returncode}",
            text=text,
            exit_code=proc.returncode,
            truncated=truncated,
        )


def _minimal_env() -> dict[str, str]:
    """Pass through PATH/HOME/etc. so the user's bash works as expected,
    but drop anything obviously secret-flavoured. The trust model is
    'user's machine, user's risk'; this is hygiene, not security."""
    keep = {
        "PATH",
        "HOME",
        "USER",
        "LOGNAME",
        "LANG",
        "LC_ALL",
        "TERM",
        "SHELL",
        "TMPDIR",
    }
    return {k: v for k, v in os.environ.items() if k in keep}


def _truncate(raw: bytes) -> tuple[str, bool]:
    if len(raw) <= MAX_OUTPUT_BYTES:
        return raw.decode("utf-8", errors="replace"), False
    head = raw[:MAX_OUTPUT_BYTES]
    return (
        head.decode("utf-8", errors="replace")
        + f"\n[…truncated {len(raw) - MAX_OUTPUT_BYTES} bytes…]",
        True,
    )


async def _terminate(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    try:
        proc.send_signal(signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        await asyncio.wait_for(proc.wait(), timeout=GRACE_BEFORE_KILL)
        return
    except asyncio.TimeoutError:
        pass
    try:
        proc.kill()
    except ProcessLookupError:
        return
    try:
        await proc.wait()
    except Exception:  # noqa: BLE001
        pass
