import pytest

from dualai.schemas.action import Bash, Click
from dualai.tools.shell import MAX_OUTPUT_BYTES, ShellTool


@pytest.mark.unit
@pytest.mark.asyncio
async def test_runs_simple_command(tmp_path):
    tool = ShellTool(workdir=tmp_path)
    r = await tool.execute(Bash(command="echo hello"))
    assert r.ok is True
    assert r.exit_code == 0
    assert "hello" in r.text


@pytest.mark.unit
@pytest.mark.asyncio
async def test_uses_workdir_as_cwd(tmp_path):
    (tmp_path / "marker").write_text("x")
    tool = ShellTool(workdir=tmp_path)
    r = await tool.execute(Bash(command="ls"))
    assert "marker" in r.text


@pytest.mark.unit
@pytest.mark.asyncio
async def test_non_zero_exit_marks_not_ok(tmp_path):
    tool = ShellTool(workdir=tmp_path)
    r = await tool.execute(Bash(command="exit 7"))
    assert r.ok is False
    assert r.exit_code == 7
    assert "exit 7" in (r.error or "")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_timeout_kills_long_command(tmp_path):
    tool = ShellTool(workdir=tmp_path)
    r = await tool.execute(Bash(command="sleep 10", timeout_sec=1))
    assert r.ok is False
    assert "timeout" in (r.error or "")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_truncates_huge_output(tmp_path):
    tool = ShellTool(workdir=tmp_path)
    # roughly 32KB of output
    r = await tool.execute(
        Bash(command=f"yes hello | head -c {MAX_OUTPUT_BYTES * 4}")
    )
    assert r.truncated is True
    assert "truncated" in r.text


@pytest.mark.unit
@pytest.mark.asyncio
async def test_rejects_non_bash_action(tmp_path):
    tool = ShellTool(workdir=tmp_path)
    r = await tool.execute(Click(index=0))
    assert r.ok is False
    assert "ShellTool cannot execute" in r.error
