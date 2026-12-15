#!/usr/bin/env bash
# Run before the refresh and the backup (ExecStartPre): if arango-objects isn't
# running, start it and wait until it answers.
#
# Why: after the 2026-11-14 reboot it stayed down for 18h, the refresh and backup
# both failed, and the whole repair was one `docker start`. Tony worries any alert
# channel would drown in noise, so the timers repair what they can themselves, and
# the MCP server's health notice reports what they can't.
set -euo pipefail
CONTAINER="${CONTAINER:-arango-objects}"
PORT="${HOST_PORT:-8532}"
WAIT="${WAIT_SECONDS:-600}"
DOCKER_WAIT="${DOCKER_WAIT_SECONDS:-2700}"

# Docker Desktop starts only when Tony logs in to Windows, so after a Windows Update reboot
# a timer can fire before the daemon exists. The 2026-12-11 backup failed that way. Wait
# for it (default 45 min, under the backup's 3 h timeout), then fail loudly as before.
for _ in $(seq 1 $((DOCKER_WAIT / 15))); do
  docker info >/dev/null 2>&1 && break
  sleep 15
done
docker info >/dev/null 2>&1 || { echo "docker daemon not available after ${DOCKER_WAIT}s" >&2; exit 1; }

if [ "$(docker inspect -f '{{.State.Running}}' "$CONTAINER")" != "true" ]; then
  echo "$CONTAINER was not running ($(docker inspect -f '{{.State.Status}} exit={{.State.ExitCode}} finished={{.State.FinishedAt}}' "$CONTAINER")); starting it"
  docker start "$CONTAINER" >/dev/null
fi
# 401 (no credentials) or 200 means it is serving; 503 means still starting.
for _ in $(seq 1 $((WAIT / 5))); do
  code="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/_api/version" || true)"
  case "$code" in 200|401) exit 0;; esac
  sleep 5
done
echo "$CONTAINER did not answer on $PORT within ${WAIT}s" >&2
exit 1
