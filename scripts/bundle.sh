#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

PROJECT="dualai"
DEFAULT_PORT="12000"
TAG=""
PLATFORM="linux/amd64"
OUTPUT_DIR="dist"

usage() {
  cat <<EOF
Usage: ./scripts/bundle.sh [--tag TAG] [--platform PLATFORM] [--output DIR]
       ./scripts/bundle.sh help

Creates an offline deployment tarball for ${PROJECT}.

Flags:
  --tag TAG             Image/archive tag. Default: git short SHA or timestamp.
  --platform PLATFORM   Docker build platform. Default: linux/amd64.
  --output DIR          Output directory. Default: dist.
  help, -h, --help      Show this help.

Bundle layout:
  <output>/${PROJECT}-<tag>-<arch>.tar.gz
    image.tar.gz
    docker-compose.yml
    .env.example
    install.sh
    INSTALL.md

Examples:
  ./scripts/bundle.sh
  ./scripts/bundle.sh --tag v1.0.0 --platform linux/arm64
EOF
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    help|-h|--help)
      usage
      exit 0
      ;;
    --tag)
      TAG="${2:?--tag requires a value}"
      shift 2
      ;;
    --platform)
      PLATFORM="${2:?--platform requires a value}"
      shift 2
      ;;
    --output)
      OUTPUT_DIR="${2:?--output requires a value}"
      shift 2
      ;;
    *)
      usage >&2
      exit 2
      ;;
  esac
done

need() {
  if ! command -v "$1" >/dev/null 2>&1; then
    echo "$1 is required" >&2
    exit 1
  fi
}

need docker
docker buildx version >/dev/null 2>&1 || {
  echo "docker buildx is required" >&2
  exit 1
}

if [ ! -f Dockerfile ]; then
  echo "Dockerfile is required to create an offline bundle." >&2
  echo "This repo currently has no Dockerfile, so no bundle was built." >&2
  exit 1
fi

if [ -z "$TAG" ]; then
  TAG="$(git rev-parse --short HEAD 2>/dev/null || date +%Y%m%d%H%M%S)"
fi

ARCH="${PLATFORM#*/}"
IMAGE="${PROJECT}:${TAG}"
WORK="$(mktemp -d)"
cleanup() {
  rm -rf "$WORK"
}
trap cleanup EXIT

mkdir -p "$OUTPUT_DIR"
ARCHIVE="${OUTPUT_DIR}/${PROJECT}-${TAG}-${ARCH}.tar.gz"

docker buildx build --platform "$PLATFORM" -t "$IMAGE" --load .
docker save "$IMAGE" | gzip >"$WORK/image.tar.gz"

cat >"$WORK/docker-compose.yml" <<EOF
services:
  app:
    image: ${IMAGE}
    restart: unless-stopped
    env_file: .env
    ports:
      - "\${PORT:-${DEFAULT_PORT}}:${DEFAULT_PORT}"
EOF

if [ -f .env.example ]; then
  cp .env.example "$WORK/.env.example"
else
  cat >"$WORK/.env.example" <<EOF
PORT=${DEFAULT_PORT}
ANTHROPIC_API_KEY=
EOF
fi

cat >"$WORK/install.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

need() {
  if ! command -v "$1" >/dev/null 2>&1; then
    echo "$1 is required" >&2
    exit 1
  fi
}

secret() {
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex 32
  else
    LC_ALL=C tr -dc 'a-f0-9' </dev/urandom | head -c 64
    echo
  fi
}

create_env() {
  while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in
      ''|'#'*)
        printf '%s\n' "$line"
        ;;
      *=*)
        key="${line%%=*}"
        value="${line#*=}"
        upper="$(printf '%s' "$key" | tr '[:lower:]' '[:upper:]')"
        if [ -z "$value" ] && [[ "$upper" == *SECRET* || "$upper" == *KEY* || "$upper" == *TOKEN* ]]; then
          printf '%s=%s\n' "$key" "$(secret)"
        else
          printf '%s\n' "$line"
        fi
        ;;
      *)
        printf '%s\n' "$line"
        ;;
    esac
  done < .env.example > .env
}

need docker
docker compose version >/dev/null 2>&1 || {
  echo "Docker Compose is required" >&2
  exit 1
}

if [ -f image.tar.gz ]; then
  docker load -i image.tar.gz
  mv image.tar.gz image.tar.gz.loaded
fi

if [ ! -f .env ]; then
  create_env
  echo ".env created from .env.example. Edit .env, then run ./install.sh again."
  exit 0
fi

docker compose up -d
docker compose ps
echo "Logs: docker compose logs -f"
echo "Stop: docker compose down"
EOF
chmod +x "$WORK/install.sh"

cat >"$WORK/INSTALL.md" <<EOF
# ${PROJECT} offline install

1. Extract this tarball on the target host.
2. Run \`./install.sh\`.
3. Edit the generated \`.env\`.
4. Run \`./install.sh\` again to start the service.

Useful commands:
- \`docker compose ps\`
- \`docker compose logs -f\`
- \`docker compose down\`
EOF

tar -C "$WORK" -czf "$ARCHIVE" image.tar.gz docker-compose.yml .env.example install.sh INSTALL.md
echo "$ARCHIVE"
