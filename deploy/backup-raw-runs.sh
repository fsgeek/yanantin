#!/usr/bin/env bash
# Ship each complete raw collector run under ~/.yanantin/collect/<kind>/<run>/ to wam-nuc once,
# age-encrypted, and keep it there. (2026-12-27, register item raw-runs-backup.)
#
# Why: the nightly backup dumps only the databases. The raw runs are the retained source
# records, and the Graph mail runs hold the only copy of message bodies (the database holds
# every other field and a pointer back). Until this, they lived on one disk.
#
# A run is complete when its MANIFEST.json exists (collectors write it last), and a complete
# run never changes, so each is shipped exactly once and never pruned remotely: the remote copy
# is the durable raw record. Not to Azure: that container expires blobs after 35 days.
# Same age recipient as the database backups; only pundit holds the key, so wam-nuc holds
# ciphertext only. The runs live under backups/arango-objects/raw-runs because pundit's restore
# key is limited to that tree (read-only rrsync); the nightly prune there touches only 20*Z.
#
# Each run: tar | age | ssh tee to wam-nuc, sha256 of what was sent compared with what was
# stored, then a local SHIPPED.json marker (sha, remote path, time). Collectors and landers
# never read SHIPPED.json. One JSON status line per night in raw-backup-log.jsonl. Any failure exits
# non-zero; a run without a marker is retried the next night.
set -euo pipefail

COLLECT="${COLLECT:-$HOME/.yanantin/collect}"
REMOTE="${REMOTE:-wam-nuc}"
REMOTE_ROOT="${REMOTE_ROOT:-backups/arango-objects/raw-runs}"
RECIPIENT_FILE="${RECIPIENT_FILE:-$HOME/.yanantin/config/backup-age.pub}"
LOG="$COLLECT/raw-backup-log.jsonl"
TS="$(date -u +%Y%m%dT%H%M%SZ)"
SHIPPED=0
BYTES=0
CURRENT="start"

status() {  # status <ok|failed> [extra-json-fields]
  local line
  line="{\"run\":\"$TS\",\"status\":\"$1\",\"at\":\"$CURRENT\",\"shipped\":$SHIPPED,\"bytes\":$BYTES,\"finished\":\"$(date -u +%FT%TZ)\"${2:+,$2}}"
  echo "$line" >> "$LOG"
  echo "$line"
}
trap 'status failed; exit 1' ERR

RECIPIENT="$(cat "$RECIPIENT_FILE")"
[ -n "$RECIPIENT" ]

for manifest in "$COLLECT"/*/*/MANIFEST.json; do
  [ -e "$manifest" ] || continue
  run_dir="$(dirname "$manifest")"
  [ -e "$run_dir/SHIPPED.json" ] && continue
  kind="$(basename "$(dirname "$run_dir")")"
  run="$(basename "$run_dir")"
  CURRENT="$kind/$run"
  dest="$REMOTE_ROOT/$kind/$run.tar.age"

  ssh -o BatchMode=yes "$REMOTE" "mkdir -p $REMOTE_ROOT/$kind"
  # Markers (ours, and the landers' LANDED.json) are derived state, not raw: excluded, so the
  # ciphertext holds exactly what the collector wrote.
  sent="$(tar -C "$(dirname "$run_dir")" --exclude=SHIPPED.json --exclude=LANDED.json -cf - "$run" \
          | age -r "$RECIPIENT" \
          | ssh -o BatchMode=yes "$REMOTE" "tee $dest.partial | sha256sum" | cut -d' ' -f1)"
  stored="$(ssh -o BatchMode=yes "$REMOTE" "sha256sum $dest.partial" | cut -d' ' -f1)"
  [ -n "$sent" ] && [ "$sent" = "$stored" ]
  size="$(ssh -o BatchMode=yes "$REMOTE" "stat -c %s $dest.partial && mv $dest.partial $dest && echo '$sent  $run.tar.age' > $dest.sha256")"
  size="${size%%$'\n'*}"

  umask 077
  printf '{"sha256":"%s","bytes":%s,"remote":"%s:%s","shipped_at":"%s"}\n' \
    "$sent" "$size" "$REMOTE" "$dest" "$(date -u +%FT%TZ)" > "$run_dir/SHIPPED.json"
  SHIPPED=$((SHIPPED + 1))
  BYTES=$((BYTES + size))
done

CURRENT="done"
status ok
scp -q "$LOG" "$REMOTE:$REMOTE_ROOT/raw-backup-log.jsonl"
