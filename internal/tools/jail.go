package tools

import (
	"fmt"
	"path/filepath"
	"strings"
)

func resolveInJail(workdir, path string) (string, error) {
	if path == "" {
		return "", fmt.Errorf("path is empty")
	}
	root, err := filepath.Abs(workdir)
	if err != nil {
		return "", err
	}
	target := path
	if !filepath.IsAbs(target) {
		target = filepath.Join(root, target)
	}
	target, err = filepath.Abs(target)
	if err != nil {
		return "", err
	}
	rel, err := filepath.Rel(root, target)
	if err != nil {
		return "", err
	}
	if rel == "." || (!strings.HasPrefix(rel, ".."+string(filepath.Separator)) && rel != "..") {
		return target, nil
	}
	return "", fmt.Errorf("path escapes workdir: %s", path)
}
