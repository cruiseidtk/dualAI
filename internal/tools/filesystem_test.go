package tools

import (
	"context"
	"os"
	"path/filepath"
	"testing"

	"github.com/cruiseidtk/dualai/internal/protocol"
)

func TestFilesystemReadAndEdit(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "x.txt")
	if err := os.WriteFile(path, []byte("hello\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	fs := FilesystemTool{Workdir: dir}
	read := fs.Execute(context.Background(), protocol.Action{Action: "read_file", Path: "x.txt"})
	if !read.OK || read.Text == nil || *read.Text != "hello\n" {
		t.Fatalf("bad read: %+v", read)
	}
	edit := fs.Execute(context.Background(), protocol.Action{
		Action:    "edit_file",
		Path:      "x.txt",
		OldString: "hello",
		NewString: "world",
	})
	if !edit.OK {
		t.Fatalf("bad edit: %+v", edit)
	}
	got, _ := os.ReadFile(path)
	if string(got) != "world\n" {
		t.Fatalf("got %q", got)
	}
}

func TestFilesystemRejectsEscape(t *testing.T) {
	dir := t.TempDir()
	fs := FilesystemTool{Workdir: dir}
	result := fs.Execute(context.Background(), protocol.Action{Action: "read_file", Path: "../x"})
	if result.OK {
		t.Fatalf("expected jail failure: %+v", result)
	}
}
