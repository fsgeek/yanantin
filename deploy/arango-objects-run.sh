#!/usr/bin/env bash
# How arango-objects (yanantin's file index, host port 8532) is created. The data
# lives in a named volume ($VOLUME below), so recreating the container keeps it.
#
# 2026-12-29: the volume is yanantin-objects-data-r20261228. The old one,
# yanantin-objects-data, hit RocksDB block-checksum corruption during the morning landing
# (first logged 11:48:37Z). It was rebuilt from the 12-28 snapshot (taken before the
# corruption) with the users carried over from a _users dump; every collection count
# matched. The old volume and its stopped container (arango-objects-corrupt-20261229) are
# kept as evidence until the cause is understood. Stop the refresh and check for running queries first.
#
# ARANGODB_OVERRIDE_DETECTED_TOTAL_MEMORY must sit well below the 12 GiB cap and
# below the landing's 9 GiB memory guard (scripts/land_full_corpus.py). ArangoDB
# sizes its caches from this number. At 12G it settled at 9.5-11 GiB, the guard
# held every landing for its full hour, and the 2026-11-07 and 2026-11-09 refreshes
# failed. At 8G (recreated 2026-11-09) a full refresh peaked at 5.25 GiB.
#
# No bind mount for the root password (removed 2026-11-15). The entrypoint reads
# ARANGO_ROOT_PASSWORD_FILE only when the volume is uninitialized, so on every
# normal start the mount did nothing. But its source lived in the Ubuntu WSL
# distro, and after the 2026-11-14 reboot Docker Desktop restarted the three
# volume-only arango containers and not this one (RestartCount 0, despite
# --restart always). To initialize a fresh volume, add back for that one run:
#   -v "$HOME/.yanantin/config/secrets/arango-objects-root:/run/secrets/arango-root:ro" \
#   -e ARANGO_ROOT_PASSWORD_FILE=/run/secrets/arango-root \
#
# Bound to 127.0.0.1 only (2026-12-06). Before, -p 8532:8529 published it on every
# interface, and the whole LAN could reach it (tested from wam-nuc: open on both of
# WAM-THREADRIPPER's addresses, password-protected). Nothing remote needs it: remote
# walks ship files over ssh and land locally; objects.ini says localhost. On the
# recreate, Docker Desktop's forwarder first refused 127.0.0.1:8532 ("ports are not
# available ... status: 500") and left the container created but stopped; a plain
# `docker start arango-objects` a minute later worked. Check it is up before leaving.
set -euo pipefail
VOLUME="${VOLUME:-yanantin-objects-data-r20261228}"

docker run -d --name arango-objects --restart always \
  --memory 12g --memory-swap 24g \
  -p 127.0.0.1:8532:8529 \
  -v "$VOLUME":/var/lib/arangodb3 \
  -e ARANGODB_OVERRIDE_DETECTED_TOTAL_MEMORY=8G \
  arangodb/enterprise:3.12.9.4
