from dualai.llm import picker


def _clear_keys(monkeypatch):
    for var, _label, _ok in picker._API_KEY_VARS:
        monkeypatch.delenv(var, raising=False)
    for v in ("GOOGLE_GENAI_USE_VERTEXAI", "GOOGLE_GENAI_USE_GCA"):
        monkeypatch.delenv(v, raising=False)


def _no_clis(monkeypatch):
    monkeypatch.setattr(picker.shutil, "which", lambda _name: None)


def _no_login(monkeypatch):
    monkeypatch.setattr(picker, "_claude_logged_in", lambda: False)
    monkeypatch.setattr(picker, "_codex_logged_in", lambda: False)
    monkeypatch.setattr(picker, "_gemini_logged_in", lambda: False)


def _all_logged_in(monkeypatch):
    monkeypatch.setattr(picker, "_claude_logged_in", lambda: True)
    monkeypatch.setattr(picker, "_codex_logged_in", lambda: True)
    monkeypatch.setattr(picker, "_gemini_logged_in", lambda: True)


# ── env detection ───────────────────────────────────────────────────


def test_detect_keys_picks_up_present_vars(monkeypatch):
    _clear_keys(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai-x")
    keys = picker.detect_keys()
    assert keys["ANTHROPIC_API_KEY"] is True
    assert keys["OPENAI_API_KEY"] is True
    assert keys["GEMINI_API_KEY"] is False


def test_detect_keys_treats_blank_as_absent(monkeypatch):
    _clear_keys(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "   ")
    assert picker.detect_keys()["ANTHROPIC_API_KEY"] is False


def test_detect_clis_uses_shutil_which(monkeypatch):
    monkeypatch.setattr(
        picker.shutil,
        "which",
        lambda name: f"/fake/{name}" if name == "claude" else None,
    )
    clis = picker.detect_clis()
    assert clis["claude"] == "/fake/claude"
    assert clis["codex"] is None
    assert clis["gemini"] is None


# ── per-backend probes ──────────────────────────────────────────────


def test_probe_api_needs_anthropic_key(monkeypatch):
    _clear_keys(monkeypatch)
    p = picker._probe_api()
    assert p.ok is False
    assert "ANTHROPIC_API_KEY" in p.hint

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    assert picker._probe_api().ok is True


def test_probe_claude_excluded_when_not_on_path(monkeypatch):
    _clear_keys(monkeypatch)
    _no_clis(monkeypatch)
    _no_login(monkeypatch)
    p = picker._probe_claude()
    assert p.ok is False
    assert "PATH" in p.hint


def test_probe_claude_excluded_when_not_logged_in(monkeypatch):
    _clear_keys(monkeypatch)
    monkeypatch.setattr(
        picker.shutil,
        "which",
        lambda n: f"/fake/{n}" if n == "claude" else None,
    )
    _no_login(monkeypatch)
    p = picker._probe_claude()
    assert p.ok is False
    assert "logged in" in p.hint or "authenticate" in p.hint


def test_probe_claude_ok_when_projects_dir_has_entries(monkeypatch):
    _clear_keys(monkeypatch)
    monkeypatch.setattr(
        picker.shutil,
        "which",
        lambda n: f"/fake/{n}" if n == "claude" else None,
    )
    monkeypatch.setattr(picker, "_claude_logged_in", lambda: True)
    p = picker._probe_claude()
    assert p.ok is True


def test_probe_claude_ignores_anthropic_key(monkeypatch):
    """ANTHROPIC_API_KEY is intentionally NOT a claude-CLI auth signal.

    The cli_client strips that env var before invoking claude (a stale
    key would otherwise sabotage the user's subscription), so counting
    it as "claude is authenticated" would yield a falsely-OK menu entry
    that fails on first use. Users with only an API key should pick the
    ``api`` backend, not ``claude``.
    """
    monkeypatch.setattr(
        picker.shutil,
        "which",
        lambda n: f"/fake/{n}" if n == "claude" else None,
    )
    monkeypatch.setattr(picker, "_claude_logged_in", lambda: False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    assert picker._probe_claude().ok is False


def test_probe_gemini_excluded_when_not_authenticated(monkeypatch):
    """The exact case from the user bug: gemini binary present but
    no settings.json / GEMINI_API_KEY → must NOT show in menu."""
    _clear_keys(monkeypatch)
    monkeypatch.setattr(
        picker.shutil,
        "which",
        lambda n: f"/fake/{n}" if n == "gemini" else None,
    )
    monkeypatch.setattr(picker, "_gemini_logged_in", lambda: False)
    p = picker._probe_gemini()
    assert p.ok is False
    assert "logged in" in p.hint or "GEMINI_API_KEY" in p.hint


def test_probe_gemini_ok_with_settings_file(monkeypatch):
    monkeypatch.setattr(
        picker.shutil,
        "which",
        lambda n: f"/fake/{n}" if n == "gemini" else None,
    )
    monkeypatch.setattr(picker, "_gemini_logged_in", lambda: True)
    assert picker._probe_gemini().ok is True


def test_probe_codex_ok_with_auth_file(monkeypatch):
    monkeypatch.setattr(
        picker.shutil,
        "which",
        lambda n: f"/fake/{n}" if n == "codex" else None,
    )
    monkeypatch.setattr(picker, "_codex_logged_in", lambda: True)
    assert picker._probe_codex().ok is True


# ── runnable_options + pick_backend ─────────────────────────────────


def test_runnable_options_filters_to_authenticated_only(monkeypatch):
    _clear_keys(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    monkeypatch.setattr(picker.shutil, "which", lambda n: f"/fake/{n}")
    monkeypatch.setattr(picker, "_claude_logged_in", lambda: True)
    monkeypatch.setattr(picker, "_codex_logged_in", lambda: False)
    monkeypatch.setattr(picker, "_gemini_logged_in", lambda: False)
    backends = [o.backend for o in picker.runnable_options()]
    assert "api" in backends
    assert "claude" in backends
    assert "codex" not in backends
    assert "gemini" not in backends


def test_pick_backend_returns_none_when_no_options(monkeypatch, capsys):
    _clear_keys(monkeypatch)
    _no_clis(monkeypatch)
    _no_login(monkeypatch)
    result = picker.pick_backend(role="planner")
    err = capsys.readouterr().err
    assert result is None
    assert "no usable backend" in err.lower()


def test_pick_backend_auto_selects_when_one_option(monkeypatch, capsys):
    _clear_keys(monkeypatch)
    _no_clis(monkeypatch)
    _no_login(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    result = picker.pick_backend(role="executor")
    assert result == "api"
    assert "auto-selecting" in capsys.readouterr().err.lower()


def test_pick_backend_prompts_when_multiple(monkeypatch, capsys):
    _clear_keys(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    monkeypatch.setattr(picker.shutil, "which", lambda n: f"/fake/{n}")
    _all_logged_in(monkeypatch)
    inputs = iter(["3"])
    monkeypatch.setattr("builtins.input", lambda _prompt: next(inputs))
    result = picker.pick_backend(role="planner")
    # all 4 in menu; pick #3 → codex (api/claude/codex/gemini order)
    assert result == "codex"


def test_pick_backend_accepts_name_input(monkeypatch):
    _clear_keys(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    monkeypatch.setattr(
        picker.shutil,
        "which",
        lambda n: f"/fake/{n}" if n == "claude" else None,
    )
    monkeypatch.setattr(picker, "_claude_logged_in", lambda: True)
    monkeypatch.setattr(picker, "_codex_logged_in", lambda: False)
    monkeypatch.setattr(picker, "_gemini_logged_in", lambda: False)
    monkeypatch.setattr("builtins.input", lambda _prompt: "claude")
    assert picker.pick_backend(role="planner") == "claude"


def test_pick_backend_eof_returns_none(monkeypatch):
    _clear_keys(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    monkeypatch.setattr(picker.shutil, "which", lambda n: f"/fake/{n}")
    _all_logged_in(monkeypatch)

    def boom(_prompt):
        raise EOFError

    monkeypatch.setattr("builtins.input", boom)
    assert picker.pick_backend(role="planner") is None


def test_status_section_shows_unauthenticated_with_hint(monkeypatch, capsys):
    """Even though gemini is excluded from the menu, it should appear
    in the status section so the user understands WHY."""
    _clear_keys(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    monkeypatch.setattr(
        picker.shutil,
        "which",
        lambda n: f"/fake/{n}" if n == "gemini" else None,
    )
    _no_login(monkeypatch)
    picker.pick_backend(role="planner")
    err = capsys.readouterr().err
    assert "gemini" in err
    assert "not logged in" in err or "GEMINI_API_KEY" in err
