#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

PROJECT="dualai"
OUTPUT_WAS_SET="${OUTPUT+x}"
OUTPUT="${OUTPUT:-dist}"
BINARY_NAME="${BINARY_NAME:-$PROJECT}"
INSTALL_BIN="${INSTALL_BIN:-}"
VERSION="${VERSION:-}"

usage() {
  cat <<EOF
Usage: ./scripts/build.sh [build|binary|clean|help] [--install|--no-install]

Builds ${PROJECT}. Go projects build a native binary; Python projects build
wheel/sdist or a PyInstaller binary.

With no command, this script detects the Python project and asks whether to
build a binary when running in an interactive terminal. In non-interactive
mode, no command defaults to wheel/sdist package build.

Artifacts:
  Wheel: ${OUTPUT}/${PROJECT}-*.whl
  sdist: ${OUTPUT}/${PROJECT}-*.tar.gz
  Binary: dist/${BINARY_NAME}

Commands:
  build   Build wheel and sdist without asking.
  binary  Build a native Go binary when go.mod exists; otherwise PyInstaller.
  clean   Remove package artifacts and PyInstaller work files.
  help    Show this help.

Environment:
  OUTPUT       Package artifact directory for build. Binary output path for binary.
               Defaults to dist for build, and dist/${BINARY_NAME} for binary.
  BINARY_NAME  Binary filename for PyInstaller builds. Default: ${PROJECT}.
  INSTALL_BIN  1 to copy binary to /usr/local/bin, 0 to skip.
  VERSION      Not supported by this static pyproject version; edit pyproject.toml.

Notes:
  When go.mod exists, binary builds use:
    go build -o dist/${BINARY_NAME} ./cmd/dualai

  Python binary builds use PyInstaller. They do not bundle Playwright browser
  binaries; install Chromium separately when browser automation is needed:
    python -m playwright install chromium

Examples:
  ./scripts/build.sh
  ./scripts/build.sh build
  ./scripts/build.sh binary --no-install
  BINARY_NAME=dualai OUTPUT=dist/dualai ./scripts/build.sh binary
  INSTALL_BIN=1 ./scripts/build.sh binary
  OUTPUT=/tmp/dualai-dist ./scripts/build.sh build
  uv tool install dist/${PROJECT}-*.whl
EOF
}

is_python_project() {
  [ -f pyproject.toml ] || [ -f requirements.txt ]
}

is_go_project() {
  [ -f go.mod ] && [ -d cmd/dualai ]
}

require_project() {
  if ! is_python_project && ! is_go_project; then
    echo "go.mod, pyproject.toml, or requirements.txt is required to build this project" >&2
    exit 1
  fi
}

check_version_override() {
  if [ -n "$VERSION" ]; then
    echo "VERSION override is not supported for this static pyproject.toml." >&2
    echo "Edit [project].version in pyproject.toml before building." >&2
    exit 2
  fi
}

python_bin() {
  command -v python3 || command -v python || true
}

build_with_uv() {
  uv build --out-dir "$OUTPUT"
}

build_with_python_build() {
  local python
  python="$(python_bin)"
  if [ -z "$python" ]; then
    echo "python3 or python is required when uv is not installed" >&2
    exit 1
  fi
  if ! "$python" -c 'import build' >/dev/null 2>&1; then
    echo "Python module 'build' is required when uv is not installed." >&2
    echo "Install it with: $python -m pip install build" >&2
    exit 1
  fi
  "$python" -m build --outdir "$OUTPUT"
}

build_package() {
  require_project
  check_version_override
  mkdir -p "$OUTPUT"

  if command -v uv >/dev/null 2>&1; then
    build_with_uv
  else
    build_with_python_build
  fi

  echo "Package artifacts:"
  find "$OUTPUT" -maxdepth 1 -type f \
    \( -name "${PROJECT}-*.whl" -o -name "${PROJECT}-*.tar.gz" \) \
    -print | sort
}

auto_build() {
  if is_go_project; then
    build_binary
    return
  fi
  if is_python_project && [ -t 0 ] && [ -t 1 ]; then
    local answer
    printf '這是 Python 專案。要打包成 binary 嗎？[y/N] '
    read -r answer
    case "$answer" in
      y|Y|yes|YES) build_binary; return ;;
    esac
  fi
  build_package
}

run_pyinstaller() {
  if command -v uv >/dev/null 2>&1; then
    uv run --extra binary python -m PyInstaller "$@"
    return 0
  fi

  local python
  python="$(python_bin)"
  if [ -z "$python" ]; then
    echo "python3 or python is required when uv is not installed" >&2
    exit 1
  fi
  if ! "$python" -c 'import PyInstaller' >/dev/null 2>&1; then
    echo "PyInstaller is required for binary builds." >&2
    echo "Install it with: $python -m pip install '.[binary]'" >&2
    exit 1
  fi
  "$python" -m PyInstaller "$@"
}

binary_output_path() {
  if [ -n "$OUTPUT_WAS_SET" ]; then
    printf '%s\n' "$OUTPUT"
  else
    printf 'dist/%s\n' "$BINARY_NAME"
  fi
}

write_pyinstaller_entrypoint() {
  local entrypoint="$1"
  mkdir -p "$(dirname "$entrypoint")"
  cat >"$entrypoint" <<'PY'
from dualai.cli import main

raise SystemExit(main())
PY
}

install_binary() {
  local output="$1"
  local target="/usr/local/bin/$BINARY_NAME"
  if [ ! -x "$output" ]; then
    echo "binary is not executable: $output" >&2
    exit 1
  fi
  if [ -w /usr/local/bin ]; then
    install -m 0755 "$output" "$target"
  else
    sudo install -m 0755 "$output" "$target"
  fi
  echo "$target"
}

maybe_install_binary() {
  local output="$1"
  case "$INSTALL_BIN" in
    1) install_binary "$output"; return ;;
    0) return ;;
    "") ;;
    *) echo "INSTALL_BIN must be 1 or 0" >&2; exit 2 ;;
  esac

  if [ -t 0 ] && [ -t 1 ]; then
    local answer
    printf 'Copy %s to /usr/local/bin/%s? [y/N] ' "$output" "$BINARY_NAME"
    read -r answer
    case "$answer" in
      y|Y|yes|YES) install_binary "$output" ;;
    esac
  fi
}

build_binary() {
  require_project
  check_version_override

  if is_go_project; then
    build_go_binary
    return
  fi

  local output
  local output_dir
  local workdir
  local entrypoint
  output="$(binary_output_path)"
  output_dir="$(dirname "$output")"
  workdir="build/pyinstaller"
  entrypoint="$workdir/${PROJECT}_entry.py"

  mkdir -p "$output_dir" "$workdir"
  rm -f "$output"
  write_pyinstaller_entrypoint "$entrypoint"

  run_pyinstaller \
    --clean \
    --onefile \
    --name "$BINARY_NAME" \
    --distpath "$output_dir" \
    --workpath "$workdir/work" \
    --specpath "$workdir/spec" \
    --paths "$ROOT/src" \
    --collect-submodules dualai \
    "$entrypoint"

  if [ "$output_dir/$BINARY_NAME" != "$output" ]; then
    mv "$output_dir/$BINARY_NAME" "$output"
  fi
  chmod +x "$output"
  if command -v file >/dev/null 2>&1; then
    file "$output"
  fi
  echo "$output"
  maybe_install_binary "$output"
}

build_go_binary() {
  local output
  output="$(binary_output_path)"
  mkdir -p "$(dirname "$output")"
  go build -o "$output" ./cmd/dualai
  chmod +x "$output"
  if command -v file >/dev/null 2>&1; then
    file "$output"
  fi
  echo "$output"
  maybe_install_binary "$output"
}

clean() {
  local binary_output
  binary_output="$(binary_output_path)"
  if [ -d "$OUTPUT" ] || [ -z "$OUTPUT_WAS_SET" ]; then
    mkdir -p "$OUTPUT"
    rm -f "$OUTPUT"/${PROJECT}-*.whl "$OUTPUT"/${PROJECT}-*.tar.gz
    rm -f "$OUTPUT"/"$BINARY_NAME"
  fi
  rm -f "$binary_output"
  rm -rf build/pyinstaller
  rm -f dist/"$BINARY_NAME"
  echo "$OUTPUT"
}

COMMAND="auto"
for arg in "$@"; do
  case "$arg" in
    build|package) COMMAND="build" ;;
    binary) COMMAND="binary" ;;
    clean) COMMAND="clean" ;;
    help|-h|--help) COMMAND="help" ;;
    --install) INSTALL_BIN=1 ;;
    --no-install) INSTALL_BIN=0 ;;
    *) usage >&2; exit 2 ;;
  esac
done

case "$COMMAND" in
  auto) auto_build ;;
  build) build_package ;;
  binary) build_binary ;;
  clean) clean ;;
  help) usage ;;
  *) usage >&2; exit 2 ;;
esac
