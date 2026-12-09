#!/usr/bin/env bash
# Nightly dump of arango-objects (yanantin's file index, port 8532), copied to
# wam-nuc. Same pattern as hamutay/deploy/backup-arango.sh, which covers only the
# 8529 server.
#
# Why: the file index moved to its own server on 2026-10-28 and nothing backed it
# up. On 2026-11-04 it held 18.6M objects, including ~454k that are the only
# record of files since deleted (copied over from apacheta before that copy was
# dropped).
#
# Each run: live counts -> arangodump inside the container -> copy out -> sha256
# manifest -> rsync to wam-nuc -> verify the remote manifest -> prune -> one JSON
# status line in backup-log.jsonl (here and on wam-nuc). Any failure exits non-zero.
set -euo pipefail

CONTAINER="${CONTAINER:-arango-objects}"
HOST_PORT="${HOST_PORT:-8532}"
LOCAL_ROOT="${LOCAL_ROOT:-/home/tony/backups/arango-objects}"
REMOTE="${REMOTE:-wam-nuc}"
REMOTE_ROOT="${REMOTE_ROOT:-backups/arango-objects}"
KEEP_LOCAL="${KEEP_LOCAL:-2}"    # this disk is 89% full (2026-11-04)
KEEP_REMOTE="${KEEP_REMOTE:-7}"
ROOT_PW_FILE="${ROOT_PW_FILE:-/home/tony/.yanantin/config/secrets/arango-objects-root}"

TS="$(date -u +%Y%m%dT%H%M%SZ)"
OUT="$LOCAL_ROOT/$TS"
LOG="$LOCAL_ROOT/backup-log.jsonl"
STAGE="start"
mkdir -p "$LOCAL_ROOT"

status() {  # status <ok|failed> <stage> [extra-json-fields]
  local line
  line="{\"run\":\"$TS\",\"status\":\"$1\",\"stage\":\"$2\",\"finished\":\"$(date -u +%FT%TZ)\"${3:+,$3}}"
  echo "$line" >> "$LOG"
  echo "$line"
}
trap 'status failed "$STAGE"; exit 1' ERR

# Credentials: the root password file. Never printed, never on a command line.
STAGE="credentials"
CONF="$(mktemp)"; chmod 600 "$CONF"
trap 'rm -f "$CONF"' EXIT
python3 - "$ROOT_PW_FILE" "$CONF" <<'EOF'
import sys
pw = open(sys.argv[1]).read().strip()
# Inside the container the server listens on 8529; the host maps it to 8532.
open(sys.argv[2], "w").write(f"[server]\nendpoint = tcp://127.0.0.1:8529\nusername = root\npassword = {pw}\n")
EOF

STAGE="counts"
mkdir -p "$OUT"
python3 - "$ROOT_PW_FILE" "$HOST_PORT" "$OUT/live-counts.json" <<'EOF'
import base64, json, sys, urllib.request
pw = open(sys.argv[1]).read().strip()
auth = "Basic " + base64.b64encode(f"root:{pw}".encode()).decode()
def q(p):
    r = urllib.request.Request(f"http://127.0.0.1:{sys.argv[2]}" + p); r.add_header("Authorization", auth)
    return json.load(urllib.request.urlopen(r, timeout=60))
counts = {}
for db in q("/_api/database")["result"]:
    counts[db] = {col["name"]: q(f"/_db/{db}/_api/collection/{col['name']}/count")["count"]
                  for col in q(f"/_db/{db}/_api/collection?excludeSystem=true")["result"]}
json.dump(counts, open(sys.argv[3], "w"), indent=1, sort_keys=True)
EOF

STAGE="dump"
docker cp "$CONF" "$CONTAINER:/tmp/backup-arango.conf"
docker exec "$CONTAINER" sh -c "rm -rf /tmp/backup-dump && arangodump --configuration /tmp/backup-arango.conf \
  --all-databases true --output-directory /tmp/backup-dump --compress-output true --threads 4 \
  --overwrite true > /tmp/backup-dump.log 2>&1; rc=\$?; rm -f /tmp/backup-arango.conf; exit \$rc"
docker cp "$CONTAINER:/tmp/backup-dump/." "$OUT/dump/"
docker cp "$CONTAINER:/tmp/backup-dump.log" "$OUT/arangodump.log"
docker exec "$CONTAINER" rm -rf /tmp/backup-dump /tmp/backup-dump.log

STAGE="manifest"
( cd "$OUT" && find dump -type f -print0 | sort -z | xargs -0 sha256sum > MANIFEST.sha256 )
SIZE="$(du -sb "$OUT" | cut -f1)"
FILES="$(wc -l < "$OUT/MANIFEST.sha256")"

# wam-nuc holds ciphertext only (2026-12-09; Pukara: for an adversary who holds the whole
# repository, an unencrypted dump is the likeliest way they came to hold it). Same age
# recipient as the Azure copy; the private key is only on pundit, which decrypts it in the
# weekly restore check, the real verification. live-counts.json (counts only) stays clear.
STAGE="copy"
ssh -o BatchMode=yes "$REMOTE" "mkdir -p $REMOTE_ROOT/$TS"
SENT_SHA="$(tar -C "$OUT" -cf - MANIFEST.sha256 live-counts.json dump \
  | age -r "$(cat "$HOME/.yanantin/config/backup-age.pub")" \
  | ssh -o BatchMode=yes "$REMOTE" "tee $REMOTE_ROOT/$TS/snapshot.tar.age | sha256sum" | cut -d' ' -f1)"
rsync -a "$OUT/live-counts.json" "$REMOTE:$REMOTE_ROOT/$TS/"

STAGE="verify-remote"
[ -n "$SENT_SHA" ]
STORED_SHA="$(ssh -o BatchMode=yes "$REMOTE" "sha256sum $REMOTE_ROOT/$TS/snapshot.tar.age" | cut -d' ' -f1)"
[ "$SENT_SHA" = "$STORED_SHA" ]
echo "$SENT_SHA  snapshot.tar.age" | ssh -o BatchMode=yes "$REMOTE" "cat > $REMOTE_ROOT/$TS/snapshot.tar.age.sha256"

# Off-site copy (2026-11-20): the snapshot, age-encrypted in the pipe, to Azure blob
# (canadacentral, cool, 30-day unlocked retention, expiry at 35 days). The SAS is
# write-only; only the restore host (pundit) can read, and only it holds the key.
# Never fails the backup (wam-nuc holds tonight's copy); the result is in the status line.
OFFSITE="\"offsite\":\"failed\""
if R="$(tar -C "$OUT" -cf - MANIFEST.sha256 live-counts.json dump \
        | age -r "$(cat "$HOME/.yanantin/config/backup-age.pub")" \
        | python3 "$(dirname "$0")/azure_put_blob.py" "yanantin/$TS.tar.age")"; then
  echo "$R" > "$OUT/offsite.json"
  OFFSITE="\"offsite\":$R"
  rsync -a "$OUT/offsite.json" "$REMOTE:$REMOTE_ROOT/$TS/" || true
else
  echo "offsite: upload failed (non-fatal)"
fi

# Tessera pilot (2026-11-16): a receipt that tonight's manifest existed by time T. Never
# fails the backup: receipts take hours, so each run fetches the earlier runs' receipts
# and submits its own. Each run's tessera/ directory follows it to wam-nuc.
TESSERA="$(dirname "$0")/tessera_receipt.py"
python3 "$TESSERA" fetch "$LOCAL_ROOT" || echo "tessera: fetch failed (non-fatal)"
python3 "$TESSERA" submit "$OUT" || echo "tessera: submit failed (non-fatal)"
for d in "$LOCAL_ROOT"/20*Z/tessera; do
  [ -d "$d" ] && { rsync -a "$d" "$REMOTE:$REMOTE_ROOT/$(basename "$(dirname "$d")")/" || echo "tessera: copy of $d failed (non-fatal)"; }
done

STAGE="prune"
ls -1d "$LOCAL_ROOT"/20*Z 2>/dev/null | sort | head -n -"$KEEP_LOCAL" | xargs -r rm -rf
ssh -o BatchMode=yes "$REMOTE" "ls -1d $REMOTE_ROOT/20*Z 2>/dev/null | sort | head -n -$KEEP_REMOTE | xargs -r rm -rf"

STAGE="done"
status ok done "\"bytes\":$SIZE,\"files\":$FILES,\"remote\":\"$REMOTE:$REMOTE_ROOT/$TS\",$OFFSITE"
scp -q "$LOG" "$REMOTE:$REMOTE_ROOT/backup-log.jsonl"
