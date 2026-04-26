"""Cwd jail helpers shared by shell + filesystem tools.

The Executor process is launched with a `workdir`. Every path the LLM
emits is resolved (following symlinks) and rejected if it escapes the
workdir. Absolute paths inside the workdir are accepted; relative
paths are anchored to the workdir, never the process's actual cwd.
"""
from __future__ import annotations

from pathlib import Path


class JailError(ValueError):
    """Raised when a path resolves outside the configured workdir."""


def resolve_in_jail(workdir: Path, raw: str) -> Path:
    """Resolve ``raw`` (absolute or relative) against ``workdir`` and
    refuse anything that escapes via ``..`` or symlink.

    The workdir itself is always allowed (so ``list_dir(".")`` works).
    Symlinks are resolved with ``strict=False`` so a path that does not
    yet exist (e.g. a file we are about to write) is still validated by
    its parent.
    """
    workdir = workdir.resolve()
    candidate = Path(raw)
    if not candidate.is_absolute():
        candidate = workdir / candidate
    # resolve(strict=False) follows symlinks where possible without
    # requiring the leaf to exist.
    resolved = candidate.resolve()
    if resolved != workdir and workdir not in resolved.parents:
        raise JailError(
            f"path escapes workdir: {raw!r} → {resolved} (workdir={workdir})"
        )
    return resolved
