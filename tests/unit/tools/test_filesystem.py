import pytest

from dualai.schemas.action import (
    Bash,
    EditFile,
    ListDir,
    ReadFile,
    WriteFile,
)
from dualai.tools.filesystem import FilesystemTool


@pytest.mark.unit
@pytest.mark.asyncio
async def test_read_existing_file(tmp_path):
    (tmp_path / "x.txt").write_text("hello")
    tool = FilesystemTool(workdir=tmp_path)
    r = await tool.execute(ReadFile(path="x.txt"))
    assert r.ok is True
    assert r.text == "hello"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_read_with_offset_and_limit(tmp_path):
    (tmp_path / "x.txt").write_text("a\nb\nc\nd\ne\n")
    tool = FilesystemTool(workdir=tmp_path)
    r = await tool.execute(ReadFile(path="x.txt", offset=1, limit=2))
    assert r.text == "b\nc\n"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_read_missing_file(tmp_path):
    tool = FilesystemTool(workdir=tmp_path)
    r = await tool.execute(ReadFile(path="nope.txt"))
    assert r.ok is False
    assert r.error == "file not found"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_read_rejects_binary(tmp_path):
    (tmp_path / "bin").write_bytes(b"\xff\xfe\x00\x01")
    tool = FilesystemTool(workdir=tmp_path)
    r = await tool.execute(ReadFile(path="bin"))
    assert r.ok is False
    assert "UTF-8" in r.error


@pytest.mark.unit
@pytest.mark.asyncio
async def test_path_jail_rejects_parent_traversal(tmp_path):
    inner = tmp_path / "inner"
    inner.mkdir()
    tool = FilesystemTool(workdir=inner)
    (tmp_path / "outside.txt").write_text("nope")
    r = await tool.execute(ReadFile(path="../outside.txt"))
    assert r.ok is False
    assert "escapes workdir" in r.error


@pytest.mark.unit
@pytest.mark.asyncio
async def test_path_jail_rejects_absolute_outside(tmp_path):
    inner = tmp_path / "inner"
    inner.mkdir()
    tool = FilesystemTool(workdir=inner)
    r = await tool.execute(ReadFile(path="/etc/passwd"))
    assert r.ok is False


@pytest.mark.unit
@pytest.mark.asyncio
async def test_write_creates_parents(tmp_path):
    tool = FilesystemTool(workdir=tmp_path)
    r = await tool.execute(WriteFile(path="a/b/c.txt", content="hi"))
    assert r.ok is True
    assert (tmp_path / "a" / "b" / "c.txt").read_text() == "hi"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_edit_unique_match(tmp_path):
    (tmp_path / "f.py").write_text("x = 1\ny = 2\n")
    tool = FilesystemTool(workdir=tmp_path)
    r = await tool.execute(
        EditFile(path="f.py", old_string="x = 1", new_string="x = 99")
    )
    assert r.ok is True
    assert (tmp_path / "f.py").read_text() == "x = 99\ny = 2\n"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_edit_rejects_non_unique_without_replace_all(tmp_path):
    (tmp_path / "f.py").write_text("a\na\n")
    tool = FilesystemTool(workdir=tmp_path)
    r = await tool.execute(
        EditFile(path="f.py", old_string="a", new_string="b")
    )
    assert r.ok is False
    assert "not unique" in r.error


@pytest.mark.unit
@pytest.mark.asyncio
async def test_edit_replace_all(tmp_path):
    (tmp_path / "f.py").write_text("a\na\n")
    tool = FilesystemTool(workdir=tmp_path)
    r = await tool.execute(
        EditFile(
            path="f.py", old_string="a", new_string="b", replace_all=True
        )
    )
    assert r.ok is True
    assert (tmp_path / "f.py").read_text() == "b\nb\n"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_edit_old_string_not_found(tmp_path):
    (tmp_path / "f.py").write_text("hello")
    tool = FilesystemTool(workdir=tmp_path)
    r = await tool.execute(
        EditFile(path="f.py", old_string="xyz", new_string="q")
    )
    assert r.ok is False
    assert "not found" in r.error


@pytest.mark.unit
@pytest.mark.asyncio
async def test_list_dir(tmp_path):
    (tmp_path / "a.txt").write_text("")
    (tmp_path / "sub").mkdir()
    tool = FilesystemTool(workdir=tmp_path)
    r = await tool.execute(ListDir(path="."))
    assert r.ok is True
    # dirs first, then files
    assert "sub/" in r.text
    assert "a.txt" in r.text


@pytest.mark.unit
@pytest.mark.asyncio
async def test_list_missing_dir(tmp_path):
    tool = FilesystemTool(workdir=tmp_path)
    r = await tool.execute(ListDir(path="nope"))
    assert r.ok is False


@pytest.mark.unit
@pytest.mark.asyncio
async def test_filesystem_rejects_unrelated_action(tmp_path):
    tool = FilesystemTool(workdir=tmp_path)
    r = await tool.execute(Bash(command="ls"))
    assert r.ok is False
    assert "FilesystemTool cannot execute" in r.error
