from pathlib import Path

from dualai.browser import session


def test_github_pat_returns_env_when_set(monkeypatch):
    monkeypatch.setenv("GITHUB_PAT", "ghp_abc")
    assert session.github_pat() == "ghp_abc"


def test_github_pat_returns_none_when_missing(monkeypatch):
    monkeypatch.delenv("GITHUB_PAT", raising=False)
    assert session.github_pat() is None


def test_storage_state_path_absent(monkeypatch, tmp_path):
    missing = tmp_path / "nope.json"
    monkeypatch.setattr(session, "STORAGE_STATE_PATH", missing)
    assert session.storage_state_path() is None


def test_storage_state_path_present(monkeypatch, tmp_path):
    present = tmp_path / "storage_state.json"
    present.write_text("{}")
    monkeypatch.setattr(session, "STORAGE_STATE_PATH", present)
    assert session.storage_state_path() == present
    assert isinstance(session.storage_state_path(), Path)
