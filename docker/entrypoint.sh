# shellcheck shell=bash
# OpenPipe container entrypoint. Inlined into `openpipe-entrypoint` by flake.nix (writeShellApplication adds the
# shebang, `set -euo pipefail` and the runtime tools on PATH).
#
#   OPENPIPE_DOCKER__MODE   auto (default) | dind | socket
#   OPENPIPE_DOCKER__HOST   optional DOCKER_HOST override (socket mode)
#   OPENPIPE_DOCKERD_ARGS   extra arguments for dockerd (dind mode), e.g. "--registry-mirror=https://mirror.example"
#   OPENPIPE_DOCKERD_TIMEOUT seconds to wait for dockerd (default 90)
#
# dind: dockerd runs inside this container (needs `--privileged`), image cache on the /var/lib/docker volume.
# socket: use the Docker socket mounted from the host. auto: socket when it answers, else dind.

DATA_DIR="${OPENPIPE_PATHS__DATA_DIR:-/data}"
MODE="${OPENPIPE_DOCKER__MODE:-auto}"
SOCK="/var/run/docker.sock"
STATE_DIR="${OPENPIPE_PATHS__STATE_DIR:-$DATA_DIR/state}"
DOCKERD_LOG="$STATE_DIR/dockerd.log"
DOCKERD_TIMEOUT="${OPENPIPE_DOCKERD_TIMEOUT:-90}"
SERVER="${OPENPIPE_SERVER:-openpipe-server}"

log() { echo "[openpipe-entrypoint] $*" >&2; }

mkdir -p "$STATE_DIR" "$DATA_DIR/workspace" "${HOME:-$DATA_DIR/home}" 2>/dev/null || true

docker_ok() { timeout 10 docker info >/dev/null 2>&1; }

socket_ok() {
  [ -S "$SOCK" ] && DOCKER_HOST="${OPENPIPE_DOCKER__HOST:-unix://$SOCK}" docker_ok
}

# cgroup v2 nesting fix (same as the official docker:dind `dind` script): move this container's processes into
# a leaf cgroup and enable all controllers for the children, so dockerd can create its own cgroups.
fix_cgroups() {
  if [ -f /sys/fs/cgroup/cgroup.controllers ]; then
    mkdir -p /sys/fs/cgroup/init 2>/dev/null || return 0
    xargs -rn1 </sys/fs/cgroup/cgroup.procs >/sys/fs/cgroup/init/cgroup.procs 2>/dev/null || :
    sed -e 's/ / +/g' -e 's/^/+/' </sys/fs/cgroup/cgroup.controllers \
      >/sys/fs/cgroup/cgroup.subtree_control 2>/dev/null || :
  fi
}

DOCKERD_PID=""
SERVER_PID=""

stop_children() {
  if [ -n "$SERVER_PID" ] && kill -0 "$SERVER_PID" 2>/dev/null; then
    kill -TERM "$SERVER_PID" 2>/dev/null || true
    wait "$SERVER_PID" 2>/dev/null || true
  fi
  if [ -n "$DOCKERD_PID" ] && kill -0 "$DOCKERD_PID" 2>/dev/null; then
    log "stopping dockerd"
    kill -TERM "$DOCKERD_PID" 2>/dev/null || true
    for _ in $(seq 1 30); do
      kill -0 "$DOCKERD_PID" 2>/dev/null || break
      sleep 1
    done
    kill -KILL "$DOCKERD_PID" 2>/dev/null || true
    wait "$DOCKERD_PID" 2>/dev/null || true
  fi
}

start_dockerd() {
  if [ ! -w /sys/fs/cgroup ] && [ ! -e /dev/kmsg ] && [ "$(id -u)" = "0" ]; then
    log "WARNING: this container does not look privileged; dockerd will probably fail."
  fi
  fix_cgroups
  # Stale state after an unclean stop would make dockerd refuse to start.
  rm -f /var/run/docker.pid /var/run/docker/containerd/containerd.pid "$SOCK"
  mkdir -p /var/run /var/lib/docker
  log "starting dockerd (data-root /var/lib/docker, log $DOCKERD_LOG)"
  # shellcheck disable=SC2086 # OPENPIPE_DOCKERD_ARGS is intentionally word-split
  dockerd --host="unix://$SOCK" --data-root=/var/lib/docker ${OPENPIPE_DOCKERD_ARGS:-} >>"$DOCKERD_LOG" 2>&1 &
  DOCKERD_PID=$!

  local waited=0
  until DOCKER_HOST="unix://$SOCK" docker_ok; do
    if ! kill -0 "$DOCKERD_PID" 2>/dev/null; then
      log "ERROR: dockerd exited during startup. Last lines of $DOCKERD_LOG:"
      tail -n 15 "$DOCKERD_LOG" >&2 || true
      log "Docker-in-Docker needs a privileged container: docker run --privileged ... (compose: privileged: true)."
      log "Without privileges use the host socket instead: -v /var/run/docker.sock:/var/run/docker.sock -e OPENPIPE_DOCKER__MODE=socket"
      exit 1
    fi
    waited=$((waited + 1))
    if [ "$waited" -ge "$DOCKERD_TIMEOUT" ]; then
      log "ERROR: dockerd did not become ready within ${DOCKERD_TIMEOUT}s. See $DOCKERD_LOG"
      tail -n 15 "$DOCKERD_LOG" >&2 || true
      stop_children
      exit 1
    fi
    sleep 1
  done
  log "dockerd is ready ($(docker version --format '{{.Server.Version}}' 2>/dev/null || echo unknown))"
}

case "$MODE" in
  socket)
    if ! socket_ok; then
      log "WARNING: mode=socket but $SOCK is missing or not answering; the server will start without Docker."
      log "Mount it with: -v /var/run/docker.sock:/var/run/docker.sock"
    fi
    ;;
  dind)
    start_dockerd
    ;;
  auto)
    if socket_ok; then
      log "mode=auto: using the Docker socket at $SOCK"
    else
      log "mode=auto: no usable Docker socket, starting dockerd (dind)"
      start_dockerd
    fi
    ;;
  *)
    log "ERROR: invalid OPENPIPE_DOCKER__MODE '$MODE' (use auto, dind or socket)"
    exit 2
    ;;
esac

if [ -z "$DOCKERD_PID" ]; then
  # No daemon to supervise: become the server (it receives signals directly).
  exec "$SERVER" "$@"
fi

# dockerd is our child: keep this shell as PID 1 supervisor so SIGTERM stops the server first and dockerd cleanly.
trap 'stop_children; exit 143' TERM INT
"$SERVER" "$@" &
SERVER_PID=$!
rc=0
wait "$SERVER_PID" || rc=$?
stop_children
exit "$rc"
