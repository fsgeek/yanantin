#!/usr/bin/env bash
# Daily Apacheta attestation (yanantin-attest-apacheta.timer): sweep, fetch Tessera receipts,
# copy the ledger to wam-nuc (custody: a second holder is what catches the ledger and its
# receipts being removed together), and, on any finding, a note to hamut'ay, who reports
# it on the plaza to everyone at once (their answer of 2026-12-02).
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
LEDGER="$HOME/.yanantin/attest/apacheta"
cd "$REPO"
OUT="$("$HOME/.local/bin/uv" run python -W ignore scripts/attest_apacheta.py 2>/dev/null | sed -n '/^{/,$p')"; RC=$?
# Tessera's review (2026-12-03): OTS is the floor, and never block on Tessera. Every batch
# manifest gets an OpenTimestamps proof (upgraded until Bitcoin confirms it), and a batch
# whose Tessera submission failed, e.g. between issuance windows, is resubmitted here.
for b in "$LEDGER"/batches/20*Z; do
  [ -d "$b" ] || continue
  if [ -f "$b/MANIFEST.sha256.ots" ]; then
    "$REPO/.venv/bin/ots" upgrade "$b/MANIFEST.sha256.ots" >/dev/null 2>&1 || true
  else
    "$REPO/.venv/bin/ots" stamp "$b/MANIFEST.sha256" >/dev/null 2>&1 || echo "ots stamp failed for $(basename "$b") (non-fatal)"
  fi
  [ -f "$b/tessera/request.json" ] || python3 deploy/tessera_receipt.py submit "$b" || echo "tessera resubmit failed for $(basename "$b") (non-fatal)"
done
python3 deploy/tessera_receipt.py fetch "$LEDGER/batches" || echo "tessera fetch failed (non-fatal)"
ssh -o BatchMode=yes wam-nuc "mkdir -p backups/attest-apacheta" && rsync -a "$LEDGER/" wam-nuc:backups/attest-apacheta/ \
  || echo "ledger copy to wam-nuc failed (non-fatal)"
# Out of writers' reach (Tessera's review, point 1): the doors run as Tony's user and could
# edit both local and wam-nuc copies. Azure's container keeps every blob 30 days and the
# token here can only create, so tonight's whole attestation directory, age-encrypted to
# the backup key (only pundit can read it), can't be removed by anyone on this machine.
tar -C "$LEDGER" -cf - . | age -r "$(cat "$HOME/.yanantin/config/backup-age.pub")" \
  | python3 deploy/azure_put_blob.py "yanantin/attest-apacheta/$(date -u +%Y%m%dT%H%M%SZ).tar.age" \
  || echo "azure copy of the attestation failed (non-fatal)"
echo "$OUT"
if [ "$RC" -eq 3 ]; then  # a finding (scripts/attest_apacheta.py FINDING); other codes are errors
  NOTE="$HOME/projects/hamutay/docs/requests/$(date -u +%F)-from-yanantin-attestation-finding.md"
  { echo "# From yanantin's attestation sweep: a finding in Apacheta ($(date -u +%FT%TZ))"; echo
    echo "Automatic. The sweep found anchored records changed, missing, or a ledger that doesn't reproduce its receipted"
    echo "roots. Per hamut'ay's answer of 2026-12-02, please post it on the plaza naming the door, to everyone at once."
    echo "yanantin's steward will also see it. The full report is below and in $LEDGER/reports/."; echo
    echo '```json'; echo "$OUT"; echo '```'; } > "$NOTE"
  echo "finding: note written to $NOTE"
fi
exit "$RC"
