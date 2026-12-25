#!/usr/bin/env bash
set -euo pipefail

# Lazy-hydration stub for mc-sandbox (Refs fekerr/mc-sandbox#4).
# Verifies host prerequisites without mutating state unless extended later.

HOST="${MC_HOST:-oci-mesh}"
MC_DIR="${MC_DIR:-/opt/minecraft}"

mode="${1:---check}"

case "$mode" in
  --check)
    echo "Checking lazy-hydration state on ${HOST}:${MC_DIR} ..."
    ssh "$HOST" "ls -la '$MC_DIR' && test -f '$MC_DIR/forwarding.secret' && echo 'forwarding.secret: OK' || echo 'forwarding.secret: MISSING'"
    ;;
  *)
    echo "Usage: $0 [--check]" >&2
    exit 1
    ;;
esac
