#!/usr/bin/env bash
set -euo pipefail

HOST="${MC_HOST:-oci-mesh}"
MC_DIR="${MC_DIR:-/opt/minecraft}"

usage() {
  echo "Usage: $0 {on|off|status}" >&2
  exit 1
}

cmd="${1:-status}"

case "$cmd" in
  on)
    ssh "$HOST" "cd '$MC_DIR' && docker compose up -d velocity && docker compose ps velocity"
    ;;
  off)
    ssh "$HOST" "cd '$MC_DIR' && docker compose stop velocity && docker compose ps velocity"
    ;;
  status)
    ssh "$HOST" "cd '$MC_DIR' && docker compose ps && ss -tlnp | grep -E '25565|25567|8130' || echo 'no-matching-listeners'"
    ;;
  *)
    usage
    ;;
esac
