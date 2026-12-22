#!/usr/bin/env bash
set -euo pipefail

VOXELPOD_VERSION="${VOXELPOD_VERSION:-latest}"
if [[ -z "${VOXELPOD_REF:-}" ]]; then
  if [[ "$VOXELPOD_VERSION" == "latest" ]]; then
    VOXELPOD_REF="main"
  else
    VOXELPOD_REF="v${VOXELPOD_VERSION#v}"
  fi
fi
RAW_BASE_URL="https://raw.githubusercontent.com/iiTzBambusel/voxelpod/${VOXELPOD_REF}"

AUTO_YES=0
CUSTOM_MODE=0
PLAYIT_MODE=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    -y|--yes)
      AUTO_YES=1
      shift
      ;;
    --custom)
      CUSTOM_MODE=1
      shift
      ;;
    --playit)
      PLAYIT_MODE=1
      shift
      ;;
    -h|--help)
      cat <<'EOF'
Usage: bash install.sh [OPTIONS]

Installs and starts VoxelPod with Docker Compose using sensible defaults.

Options:
  --playit     Include the playit.gg tunnel agent alongside VoxelPod
  -y, --yes    Start immediately with detected defaults (no confirmation prompt)
  --custom     Customize install directory, port, bind address, and data path
  -h, --help   Show this help message
EOF
      exit 0
      ;;
    *)
      printf '[VoxelPod][ERROR] Unknown option: %s\n' "$1" >&2
      exit 2
      ;;
  esac
done

log_info() {
  printf '[VoxelPod] %s\n' "$*"
}

log_error() {
  printf '[VoxelPod][ERROR] %s\n' "$*" >&2
}

require_cmd() {
  if ! command -v "$1" >/dev/null 2>&1; then
    log_error "Required command '$1' is not installed."
    exit 1
  fi
}

validate_port() {
  local port="$1"
  [[ "$port" =~ ^[0-9]+$ ]] && (( port >= 1 && port <= 65535 ))
}

validate_abs_data_dir() {
  local dir_path="$1"
  [[ -n "$dir_path" && "$dir_path" == /* ]] || return 1
  case "$dir_path" in
    *".."*) return 1 ;;
  esac
  case "$dir_path" in
    /|/etc|/var|/usr|/root|/proc|/sys|/bin|/sbin|/lib|/dev|/boot) return 1 ;;
  esac
  return 0
}

prompt_default() {
  local prompt_text="$1"
  local default_val="$2"
  local reply=""
  read -r -p "${prompt_text} [${default_val}]: " reply
  if [[ -z "$reply" ]]; then
    printf '%s' "$default_val"
  else
    printf '%s' "$reply"
  fi
}

require_cmd curl
require_cmd docker

if ! docker compose version >/dev/null 2>&1; then
  log_error "Docker Compose v2 ('docker compose') is required."
  exit 1
fi

if ! docker info >/dev/null 2>&1; then
  log_error "Cannot access Docker. Ensure Docker is running and your user is in the 'docker' group (e.g. 'sudo usermod -aG docker \$USER' followed by a new login session)."
  exit 1
fi

CURRENT_UID="$(id -u)"
CURRENT_GID="$(id -g)"
if [[ "$CURRENT_UID" -eq 0 ]]; then
  VOXELPOD_UID=1000
  VOXELPOD_GID=1000
else
  VOXELPOD_UID="$CURRENT_UID"
  VOXELPOD_GID="$CURRENT_GID"
fi

DOCKER_GID="986"
if [[ -S /var/run/docker.sock ]]; then
  DOCKER_GID="$(stat -c '%g' /var/run/docker.sock 2>/dev/null || echo '986')"
fi

INSTALL_DIR="${PWD}/voxelpod"
PORT="8000"
BIND_ADDR="0.0.0.0"
HOST_DATA_DIR=""
MODE_LABEL="VoxelPod"
COMPOSE_URL="${RAW_BASE_URL}/docker-compose.yml"
if [[ "$PLAYIT_MODE" -eq 1 ]]; then
  MODE_LABEL="VoxelPod + playit.gg"
  COMPOSE_URL="${RAW_BASE_URL}/docs/examples/docker-compose.playit.yml"
fi

if [[ "$CUSTOM_MODE" -eq 0 && "$AUTO_YES" -eq 0 ]]; then
  DISPLAY_VERSION="$VOXELPOD_VERSION"
  if [[ "$DISPLAY_VERSION" != "latest" ]]; then
    DISPLAY_VERSION="v${DISPLAY_VERSION#v}"
  fi
  printf '\n[VoxelPod] Ready to install %s (%s) with these defaults:\n' "$DISPLAY_VERSION" "$MODE_LABEL"
  printf '  Directory:  %s\n' "$INSTALL_DIR"
  printf '  Dashboard:  http://%s:%s\n' "$BIND_ADDR" "$PORT"
  printf '  Storage:    %s/data & %s/secrets\n' "$INSTALL_DIR" "$INSTALL_DIR"
  printf '  IDs:        UID=%s GID=%s DOCKER_GID=%s\n\n' "$VOXELPOD_UID" "$VOXELPOD_GID" "$DOCKER_GID"
  read -r -p "Start VoxelPod with these defaults? [Y/n]: " confirm
  if [[ "$confirm" =~ ^[Nn]$ ]]; then
    CUSTOM_MODE=1
  fi
fi

if [[ "$CUSTOM_MODE" -eq 1 ]]; then
  INSTALL_DIR="$(prompt_default "Install directory" "$INSTALL_DIR")"
  if [[ "$INSTALL_DIR" != /* ]]; then
    INSTALL_DIR="${PWD}/${INSTALL_DIR}"
  fi
  PORT="$(prompt_default "Dashboard port" "$PORT")"
  if ! validate_port "$PORT"; then
    log_error "Invalid port: '$PORT'. Must be between 1 and 65535."
    exit 1
  fi
  BIND_ADDR="$(prompt_default "Dashboard bind address (use 127.0.0.1 behind a reverse proxy)" "$BIND_ADDR")"
  HOST_DATA_DIR="$(prompt_default "Optional host data directory (leave empty for ${INSTALL_DIR}/data)" "")"
  if [[ -n "$HOST_DATA_DIR" ]]; then
    if ! validate_abs_data_dir "$HOST_DATA_DIR"; then
      log_error "Invalid host data directory: '$HOST_DATA_DIR'."
      exit 1
    fi
  fi
fi

DATA_DIR="${HOST_DATA_DIR:-${INSTALL_DIR}/data}"

PLAYIT_KEY_VALUE="${PLAYIT_SECRET_KEY:-}"
if [[ "$PLAYIT_MODE" -eq 1 && -z "$PLAYIT_KEY_VALUE" && ! -f "${INSTALL_DIR}/.env" ]]; then
  read -rs -p "playit.gg agent SECRET_KEY: " PLAYIT_KEY_VALUE
  printf '\n'
  if [[ -z "$PLAYIT_KEY_VALUE" ]]; then
    log_error "PLAYIT_SECRET_KEY is required when using --playit."
    exit 1
  fi
fi

log_info "Setting up ${INSTALL_DIR}..."
mkdir -p "$INSTALL_DIR" "$DATA_DIR" "${INSTALL_DIR}/secrets"
chmod 700 "${INSTALL_DIR}/secrets"
if [[ "$CURRENT_UID" -eq 0 ]]; then
  chown -R "${VOXELPOD_UID}:${VOXELPOD_GID}" "$DATA_DIR" "${INSTALL_DIR}/secrets"
fi
curl -fsSL "$COMPOSE_URL" -o "${INSTALL_DIR}/docker-compose.yml"

if [[ -f "${INSTALL_DIR}/.env" ]]; then
  log_info "Existing ${INSTALL_DIR}/.env found; keeping it."
else
  umask 077
  {
    printf 'VOXELPOD_VERSION=%s\n' "$VOXELPOD_VERSION"
    printf 'VOXELPOD_UID=%s\n' "$VOXELPOD_UID"
    printf 'VOXELPOD_GID=%s\n' "$VOXELPOD_GID"
    printf 'DOCKER_GID=%s\n' "$DOCKER_GID"
    printf 'VOXELPOD_BIND_ADDRESS=%s\n' "$BIND_ADDR"
    printf 'VOXELPOD_PORT=%s\n' "$PORT"
    if [[ -n "$HOST_DATA_DIR" ]]; then
      printf 'VOXELPOD_HOST_DATA_DIR=%s\n' "$HOST_DATA_DIR"
    fi
    if [[ "$PLAYIT_MODE" -eq 1 ]]; then
      printf 'PLAYIT_SECRET_KEY=%s\n' "$PLAYIT_KEY_VALUE"
    fi
  } > "${INSTALL_DIR}/.env"
  chmod 600 "${INSTALL_DIR}/.env"
fi

log_info "Pulling container images..."
(cd "$INSTALL_DIR" && docker compose pull)

log_info "Starting ${MODE_LABEL}..."
(cd "$INSTALL_DIR" && docker compose up -d --no-build)

HEALTH_HOST="$BIND_ADDR"
if [[ "$HEALTH_HOST" == "0.0.0.0" || "$HEALTH_HOST" == "::" ]]; then
  HEALTH_HOST="127.0.0.1"
fi

log_info "Waiting for VoxelPod health endpoint..."
HEALTH_OK=0
for _ in $(seq 1 30); do
  if curl -fsS "http://${HEALTH_HOST}:${PORT}/api/health" >/dev/null 2>&1; then
    HEALTH_OK=1
    break
  fi
  sleep 1
done

SETUP_TOKEN="$(
  (cd "$INSTALL_DIR" && docker compose logs voxelpod 2>&1) \
    | grep -oE 'One-Time Setup Token: [A-Za-z0-9_-]+' \
    | tail -n 1 \
    | awk '{print $4}' || true
)"

printf '\n========================================================================\n'
if [[ "$HEALTH_OK" -eq 1 ]]; then
  printf '  VoxelPod %s is running!\n' "$VOXELPOD_VERSION"
else
  printf '  VoxelPod %s was started (still warming up).\n' "$VOXELPOD_VERSION"
fi
printf '  Dashboard URL:  http://%s:%s\n' "$HEALTH_HOST" "$PORT"
if [[ -n "$SETUP_TOKEN" ]]; then
  printf '  Setup Token:    %s\n' "$SETUP_TOKEN"
else
  printf '  Setup Token:    Check "docker compose logs voxelpod 2>&1 | grep '\''One-Time Setup Token'\''"\n'
fi
if [[ "$PLAYIT_MODE" -eq 1 ]]; then
  printf '  playit.gg:      Point your Minecraft tunnel to 127.0.0.1:<server_port> (e.g. 25565)\n'
fi
printf '========================================================================\n'
