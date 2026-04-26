"""Interactive backend picker.

On `dualai run` / `dualai planner` / `dualai executor` startup (when no
``--planner``/``--executor`` flag and no env override), detect what's
*actually usable* on this machine — binary present **and** the CLI is
authenticated — and offer a numbered menu of those.

Auth detection is heuristic, not authoritative. We avoid making a paid
LLM API call at startup; instead we check filesystem markers + env
vars that signal the CLI has been logged in:

  - **api** (Anthropic SDK): ``ANTHROPIC_API_KEY`` set in env.
  - **claude** (Claude Code): binary on PATH **and** either
    ``~/.claude/projects/`` exists with prior sessions, or
    ``ANTHROPIC_API_KEY`` is set.
  - **codex** (OpenAI Codex): binary on PATH **and** either
    ``~/.codex/auth.json`` exists, or ``OPENAI_API_KEY`` is set.
  - **gemini** (Google Gemini): binary on PATH **and** either
    ``~/.gemini/settings.json`` exists, or one of
    ``GEMINI_API_KEY`` / ``GOOGLE_GENAI_USE_VERTEXAI`` /
    ``GOOGLE_GENAI_USE_GCA`` is set.

Backends that fail the check are still printed in the status section
with a hint (so the user understands why they're not in the menu),
but they are **not** offered as choices.
"""
from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from dualai.llm.cli_client import BACKENDS as CLI_BACKENDS

# env var → human label. Order matters (display order).
_API_KEY_VARS: list[tuple[str, str, bool]] = [
    # (env_var, label, drives_supported_backend)
    ("ANTHROPIC_API_KEY", "Anthropic", True),
    ("OPENAI_API_KEY", "OpenAI", False),
    ("GEMINI_API_KEY", "Google Gemini", False),
    ("GOOGLE_API_KEY", "Google (generic)", False),
    ("OPENROUTER_API_KEY", "OpenRouter", False),
    ("GROQ_API_KEY", "Groq", False),
]


@dataclass(frozen=True)
class Probe:
    """Result of probing one backend for usability."""

    backend: str          # value passed to _make_llm()
    label: str            # human description for the menu / status
    kind: str             # "api" or "cli"
    ok: bool              # ready to use right now
    hint: str = ""        # one-line reason when ok is False


def detect_keys() -> dict[str, bool]:
    """Return env_var → present (truthy)."""
    return {var: bool(os.environ.get(var, "").strip())
            for var, _label, _ok in _API_KEY_VARS}


def detect_clis() -> dict[str, str | None]:
    """Return cli_name → absolute path (or None if not installed)."""
    return {name: shutil.which(name) for name in CLI_BACKENDS}


def _has_anthropic_key() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())


def _claude_logged_in() -> bool:
    projects = Path.home() / ".claude" / "projects"
    if not projects.is_dir():
        return False
    try:
        return any(projects.iterdir())
    except OSError:
        return False


def _codex_logged_in() -> bool:
    return (Path.home() / ".codex" / "auth.json").is_file()


def _gemini_logged_in() -> bool:
    if (Path.home() / ".gemini" / "settings.json").is_file():
        return True
    return bool(
        os.environ.get("GEMINI_API_KEY")
        or os.environ.get("GOOGLE_GENAI_USE_VERTEXAI")
        or os.environ.get("GOOGLE_GENAI_USE_GCA")
    )


def _probe_api() -> Probe:
    if _has_anthropic_key():
        return Probe(
            backend="api",
            label="Anthropic API (Haiku planner / Sonnet executor)",
            kind="api",
            ok=True,
        )
    return Probe(
        backend="api",
        label="Anthropic API",
        kind="api",
        ok=False,
        hint="ANTHROPIC_API_KEY not set in env or .env",
    )


def _probe_claude() -> Probe:
    """Claude Code's CLI relies on its own subscription auth (signalled
    by ``~/.claude/projects/``). We deliberately do NOT count
    ``ANTHROPIC_API_KEY`` as authentication here: the CLI client strips
    that env var before invoking claude (a stale key in ``.env`` would
    otherwise sabotage the subscription with a 401). If the user only
    has an API key, they should pick the ``api`` backend, not ``claude``.
    """
    path = shutil.which("claude")
    if path is None:
        return Probe(
            backend="claude",
            label="claude CLI",
            kind="cli",
            ok=False,
            hint="not on PATH (install Claude Code)",
        )
    if _claude_logged_in():
        return Probe(
            backend="claude",
            label=f"claude CLI  ({path})",
            kind="cli",
            ok=True,
        )
    return Probe(
        backend="claude",
        label=f"claude CLI  ({path})",
        kind="cli",
        ok=False,
        hint=(
            "not logged in — run `claude` once to authenticate "
            "(or pick the `api` backend if you only have an API key)"
        ),
    )


def _probe_codex() -> Probe:
    path = shutil.which("codex")
    if path is None:
        return Probe(
            backend="codex",
            label="codex CLI",
            kind="cli",
            ok=False,
            hint="not on PATH",
        )
    if _codex_logged_in() or os.environ.get("OPENAI_API_KEY"):
        return Probe(
            backend="codex",
            label=f"codex CLI  ({path})",
            kind="cli",
            ok=True,
        )
    return Probe(
        backend="codex",
        label=f"codex CLI  ({path})",
        kind="cli",
        ok=False,
        hint="not logged in — run `codex login` or set OPENAI_API_KEY",
    )


def _probe_gemini() -> Probe:
    path = shutil.which("gemini")
    if path is None:
        return Probe(
            backend="gemini",
            label="gemini CLI",
            kind="cli",
            ok=False,
            hint="not on PATH",
        )
    if _gemini_logged_in():
        return Probe(
            backend="gemini",
            label=f"gemini CLI  ({path})",
            kind="cli",
            ok=True,
        )
    return Probe(
        backend="gemini",
        label=f"gemini CLI  ({path})",
        kind="cli",
        ok=False,
        hint="not logged in — run `gemini` once or set GEMINI_API_KEY",
    )


_PROBES = (_probe_api, _probe_claude, _probe_codex, _probe_gemini)


def probe_all() -> list[Probe]:
    return [p() for p in _PROBES]


def runnable_options() -> list[Probe]:
    return [p for p in probe_all() if p.ok]


def _print_status(*, file=None) -> None:
    # Resolve at call time so pytest's capsys (which swaps sys.stderr)
    # picks up our output. Binding sys.stderr as a default arg captures
    # the original stderr at import time and bypasses the swap.
    if file is None:
        file = sys.stderr
    keys = detect_keys()
    print("─── API keys in env ───", file=file)
    for var, label, supported in _API_KEY_VARS:
        present = keys.get(var, False)
        mark = "✓" if present else "·"
        suffix = "" if supported else "  (not yet supported)"
        print(f"  {mark} {var:24s} {label}{suffix}", file=file)
    print("─── Backend status ───", file=file)
    for probe in probe_all():
        if probe.ok:
            mark = "✓"
            tail = ""
        else:
            mark = "⚠"
            tail = f"  — {probe.hint}"
        print(f"  {mark} {probe.backend:8s} {probe.label}{tail}", file=file)


def pick_backend(*, role: str) -> str | None:
    """Detect, print status, prompt the user to choose. Returns the
    backend string, or ``None`` if nothing is usable / user cancels.

    - Zero usable → print actionable hint, return None.
    - One usable  → auto-pick, print the choice, return it.
    - Many usable → prompt ``[N]`` and return the chosen backend.
    """
    print(f"\ndualai — backend selection for {role}", file=sys.stderr)
    _print_status()

    options = runnable_options()
    if not options:
        print(
            "\nno usable backend found.\n"
            "  • set ANTHROPIC_API_KEY in env (or .env), or\n"
            "  • run `claude` / `codex login` / `gemini` once to "
            "authenticate the CLI you want to use.",
            file=sys.stderr,
        )
        return None

    if len(options) == 1:
        only = options[0]
        print(
            f"\nonly one usable backend — auto-selecting {only.backend}",
            file=sys.stderr,
        )
        return only.backend

    print(f"\nchoose {role} backend:", file=sys.stderr)
    for i, opt in enumerate(options, 1):
        print(f"  [{i}] {opt.backend:8s} — {opt.label}", file=sys.stderr)

    while True:
        try:
            raw = input(f"{role} backend [1-{len(options)}]: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\naborted.", file=sys.stderr)
            return None
        if not raw:
            continue
        if raw.isdigit():
            idx = int(raw)
            if 1 <= idx <= len(options):
                return options[idx - 1].backend
        for opt in options:
            if raw == opt.backend:
                return opt.backend
        print(
            f"  invalid choice {raw!r}. enter 1–{len(options)} or a name "
            f"({', '.join(o.backend for o in options)}).",
            file=sys.stderr,
        )
