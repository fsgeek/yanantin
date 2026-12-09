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
python3 deploy/tessera_receipt.py fetch "$LEDGER/batches" || echo "tessera fetch failed (non-fatal)"
ssh -o BatchMode=yes wam-nuc "mkdir -p backups/attest-apacheta" && rsync -a "$LEDGER/" wam-nuc:backups/attest-apacheta/ \
  || echo "ledger copy to wam-nuc failed (non-fatal)"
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
