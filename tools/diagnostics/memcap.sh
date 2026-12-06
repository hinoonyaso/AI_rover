#!/usr/bin/env bash
# Run a command inside a user cgroup with a hard memory cap (no swap), so a runaway process is killed alone
# instead of OOM-thrashing the Jetson into a reboot (troubleshooting/069). No sudo needed.
# 한글: 메모리 상한 안에서 실행 — 폭주하면 그 프로세스만 죽고 Jetson은 재부팅되지 않는다.
#   tools/diagnostics/memcap.sh [--max 3G] -- python3 tools/perception/camera_floor_check.py ...
set -euo pipefail
MAX=3G
if [ "${1:-}" = "--max" ]; then MAX=$2; shift 2; fi
[ "${1:-}" = "--" ] && shift
exec systemd-run --user --scope -q -p MemoryMax="$MAX" -p MemorySwapMax=0 "$@"
