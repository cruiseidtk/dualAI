package main

import (
	"os"
	"path/filepath"
	"testing"
)

func TestNormalizeRemoteCases(t *testing.T) {
	cases := map[string]string{
		"git@github.com:me/repo.git":        "https://github.com/me/repo",
		"https://github.com/me/repo.git":    "https://github.com/me/repo",
		"https://github.com/me/repo":        "https://github.com/me/repo",
		"ssh://git@gitlab.com/org/repo.git": "https://gitlab.com/org/repo",
	}
	for input, want := range cases {
		if got := normalizeRemote(input); got != want {
			t.Fatalf("normalizeRemote(%q)=%q want %q", input, got, want)
		}
	}
}

func TestResolveSSHAliasReadsConfig(t *testing.T) {
	home := t.TempDir()
	ssh := filepath.Join(home, ".ssh")
	if err := os.MkdirAll(ssh, 0o755); err != nil {
		t.Fatal(err)
	}
	config := "Host me.github.com\n  HostName github.com\n"
	if err := os.WriteFile(filepath.Join(ssh, "config"), []byte(config), 0o644); err != nil {
		t.Fatal(err)
	}
	oldHome := os.Getenv("HOME")
	t.Setenv("HOME", home)
	defer t.Setenv("HOME", oldHome)
	if got := resolveSSHAlias("me.github.com"); got != "github.com" {
		t.Fatalf("alias=%q", got)
	}
	if got := resolveSSHAlias("example.com"); got != "example.com" {
		t.Fatalf("passthrough=%q", got)
	}
}

func TestResolveURLNoGitRepoReturnsNilWithoutError(t *testing.T) {
	dir := t.TempDir()
	cwd, err := os.Getwd()
	if err != nil {
		t.Fatal(err)
	}
	if err := os.Chdir(dir); err != nil {
		t.Fatal(err)
	}
	defer os.Chdir(cwd)

	got, err := resolveURL(false)
	if err != nil {
		t.Fatalf("expected nil error in non-git dir, got %v", err)
	}
	if got != nil {
		t.Fatalf("expected nil URL, got %q", *got)
	}
}

func TestResolveURLNoURLFlagReturnsNil(t *testing.T) {
	got, err := resolveURL(true)
	if err != nil || got != nil {
		t.Fatalf("expected (nil, nil), got (%v, %v)", got, err)
	}
}

func TestResolveGoalFromArgs(t *testing.T) {
	goal, err := resolveGoal("dualai run", []string{"hello", "world"})
	if err != nil {
		t.Fatal(err)
	}
	if goal != "hello world" {
		t.Fatalf("goal=%q", goal)
	}
}
