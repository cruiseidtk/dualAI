#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

PROJECT="dualai"
OUTPUT="${OUTPUT:-dist}"
BINARY_NAME="${BINARY_NAME:-$PROJECT}"
INSTALL_BIN="${INSTALL_BIN:-}"

usage() {
  cat <<EOF
Usage: ./scripts/build.sh [binary|clean|help] [--install|--no-install]

Builds the ${PROJECT} Go binary into ${OUTPUT}/${BINARY_NAME}.

Commands:
  binary  Build the binary (default).
  clean   Remove ${OUTPUT}/${BINARY_NAME}.
  help    Show this message.

Environment overrides:
  OUTPUT       Output directory. Default: dist
  BINARY_NAME  Binary filename. Default: ${PROJECT}
  INSTALL_BIN  When set, copy the binary into this directory after build.

Flags:
  --install     Prompt (interactive) or install (when INSTALL_BIN is set)
                into INSTALL_BIN, defaulting to /usr/local/bin.
  --no-install  Skip the install prompt regardless of TTY state.
EOF
}

ASK_INSTALL="auto"
CMD=""

while [ $# -gt 0 ]; do
  case "$1" in
    --install)      ASK_INSTALL="yes" ;;
    --no-install)   ASK_INSTALL="no" ;;
    -h|--help|help) CMD="help" ;;
    binary|clean)   CMD="$1" ;;
    *) echo "unknown argument: $1" >&2; usage; exit 2 ;;
  esac
  shift || true
done

CMD="${CMD:-binary}"

if [ "$CMD" != "help" ]; then
  if [ ! -f go.mod ] || [ ! -d cmd/dualai ]; then
    echo "go.mod and cmd/dualai are required" >&2
    exit 1
  fi
fi

binary_output_path() {
  echo "${OUTPUT}/${BINARY_NAME}"
}

case "$CMD" in
  help)
    usage
    ;;
  binary)
    output="$(binary_output_path)"
    mkdir -p "$(dirname "$output")"
    go build -o "$output" ./cmd/dualai
    chmod +x "$output"
    if command -v file >/dev/null 2>&1; then
      file "$output"
    fi
    echo "$output"

    target=""
    if [ -n "$INSTALL_BIN" ]; then
      target="$INSTALL_BIN"
    elif [ "$ASK_INSTALL" = "yes" ] || { [ "$ASK_INSTALL" = "auto" ] && [ -t 0 ] && [ -t 1 ]; }; then
      default_target="/usr/local/bin"
      printf "Install %s to %s? [y/N] " "$BINARY_NAME" "$default_target" >&2
      read -r answer || answer=""
      case "$answer" in
        y|Y|yes|YES) target="$default_target" ;;
      esac
    fi
    if [ -n "$target" ]; then
      install -m 0755 "$output" "$target/$BINARY_NAME"
      echo "installed: $target/$BINARY_NAME"
    fi
    ;;
  clean)
    output="$(binary_output_path)"
    rm -f "$output"
    if [ -d "$OUTPUT" ] && [ -z "$(ls -A "$OUTPUT" 2>/dev/null)" ]; then
      rmdir "$OUTPUT"
    fi
    echo "cleaned: $output"
    ;;
  *)
    usage
    exit 2
    ;;
esac
