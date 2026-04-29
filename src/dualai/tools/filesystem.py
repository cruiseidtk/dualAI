"""FilesystemTool — read / write / edit / list_dir, all jailed to workdir.

`edit_file` mirrors Claude Code's Edit semantics: exact string match,
unique by default, with `replace_all` to widen. We refuse to write
binary files (anything that isn't valid UTF-8) so the LLM can't
silently corrupt assets it doesn't understand.
"""

from __future__ import annotations

from pathlib import Path

from dualai.schemas.action import Action, ActionResult, EditFile, ListDir, ReadFile, WriteFile
from dualai.tools._jail import JailError, resolve_in_jail

MAX_READ_BYTES = 8 * 1024


class FilesystemTool:
    handles = frozenset({"read_file", "write_file", "edit_file", "list_dir"})

    def __init__(self, *, workdir: Path) -> None:
        self._workdir = workdir.resolve()

    async def execute(self, action: Action) -> ActionResult:
        try:
            if isinstance(action, ReadFile):
                return self._read(action)
            if isinstance(action, WriteFile):
                return self._write(action)
            if isinstance(action, EditFile):
                return self._edit(action)
            if isinstance(action, ListDir):
                return self._list(action)
        except JailError as e:
            return ActionResult(ok=False, action=action.action, error=str(e))
        return ActionResult(
            ok=False,
            action=action.action,
            error=f"FilesystemTool cannot execute {action.action!r}",
        )

    async def close(self) -> None:
        return None

    # ── implementations ──────────────────────────────────────────────

    def _read(self, a: ReadFile) -> ActionResult:
        target = resolve_in_jail(self._workdir, a.path)
        if not target.exists():
            return ActionResult(ok=False, action="read_file", error="file not found")
        if not target.is_file():
            return ActionResult(ok=False, action="read_file", error="not a regular file")
        try:
            data = target.read_bytes()
        except OSError as e:
            return ActionResult(ok=False, action="read_file", error=str(e))
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return ActionResult(
                ok=False,
                action="read_file",
                error="file is not valid UTF-8 (binary?)",
            )

        lines = text.splitlines(keepends=True)
        if a.offset:
            lines = lines[a.offset :]
        if a.limit is not None:
            lines = lines[: a.limit]
        sliced = "".join(lines)

        truncated = False
        if len(sliced.encode("utf-8")) > MAX_READ_BYTES:
            sliced_bytes = sliced.encode("utf-8")[:MAX_READ_BYTES]
            sliced = sliced_bytes.decode("utf-8", errors="replace") + "\n[…truncated…]"
            truncated = True

        return ActionResult(ok=True, action="read_file", text=sliced, truncated=truncated)

    def _write(self, a: WriteFile) -> ActionResult:
        target = resolve_in_jail(self._workdir, a.path)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(a.content, encoding="utf-8")
        except OSError as e:
            return ActionResult(ok=False, action="write_file", error=str(e))
        return ActionResult(
            ok=True,
            action="write_file",
            text=f"wrote {len(a.content)} chars to {target}",
        )

    def _edit(self, a: EditFile) -> ActionResult:
        target = resolve_in_jail(self._workdir, a.path)
        if not target.exists():
            return ActionResult(ok=False, action="edit_file", error="file not found")
        try:
            content = target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as e:
            return ActionResult(ok=False, action="edit_file", error=str(e))

        count = content.count(a.old_string)
        if count == 0:
            return ActionResult(
                ok=False,
                action="edit_file",
                error="old_string not found in file",
            )
        if count > 1 and not a.replace_all:
            return ActionResult(
                ok=False,
                action="edit_file",
                error=(
                    f"old_string is not unique ({count} matches). "
                    "Set replace_all=true or expand old_string with more "
                    "surrounding context."
                ),
            )
        new_content = (
            content.replace(a.old_string, a.new_string)
            if a.replace_all
            else content.replace(a.old_string, a.new_string, 1)
        )
        try:
            target.write_text(new_content, encoding="utf-8")
        except OSError as e:
            return ActionResult(ok=False, action="edit_file", error=str(e))
        return ActionResult(
            ok=True,
            action="edit_file",
            text=f"replaced {count if a.replace_all else 1}x in {target}",
        )

    def _list(self, a: ListDir) -> ActionResult:
        target = resolve_in_jail(self._workdir, a.path)
        if not target.exists():
            return ActionResult(ok=False, action="list_dir", error="path not found")
        if not target.is_dir():
            return ActionResult(ok=False, action="list_dir", error="not a directory")
        try:
            entries = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name))
        except OSError as e:
            return ActionResult(ok=False, action="list_dir", error=str(e))
        lines = [_fmt_entry(p) for p in entries]
        body = "\n".join(lines)
        truncated = False
        if len(body) > MAX_READ_BYTES:
            body = body[:MAX_READ_BYTES] + "\n[…truncated…]"
            truncated = True
        return ActionResult(ok=True, action="list_dir", text=body, truncated=truncated)


def _fmt_entry(p: Path) -> str:
    suffix = "/" if p.is_dir() else ""
    return f"{p.name}{suffix}"
