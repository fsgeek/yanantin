#!/usr/bin/env bash
# Make HOST yanantin's restore host. Run on WAM-THREADRIPPER, which needs ssh to HOST
# (passwordless sudo there) and to wam-nuc, and the production image locally.
#
#   deploy/setup-restore-host.sh pundit
#
# What it sets up on HOST (all idempotent):
#   - /srv/restore, owned by the user;
#   - a read-only rrsync key to wam-nuc's backups, with wam-nuc's host key pinned
#     from wam-nuc itself, never trusted on first sight;
#   - the production ArangoDB (static binaries copied from the image that runs
#     arango-objects, so the restore uses the same server version);
#   - restore-check-objects.sh and its weekly user timer, with lingering;
#   - curl and age from the distribution.
#
# What it never does: copy the backup decryption key. That key reaches a new
# restore host by a pipe from an existing holder, or from Tony's RoboForm by hand
# (docs/credentials.md). Written 2026-11-19, from the pundit setup done by hand.
set -euo pipefail
HOST="$1"
R=192.168.111.160                       # wam-nuc
IMAGE=arangodb/enterprise:3.12.9.4      # keep in step with deploy/arango-objects-run.sh
VER=3.12.9.4
HERE="$(cd "$(dirname "$0")" && pwd)"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT

echo "== packages and /srv/restore on $HOST"
ssh "$HOST" "sudo -n apt-get install -y -q curl age rsync >/dev/null && sudo -n mkdir -p /srv/restore/bin && sudo -n chown -R \$USER: /srv/restore"

echo "== read-only key to wam-nuc (ECDSA P-384; EdDSA retired 2026-12-12, docs/credentials.md)"
# A key that isn't P-384 is rotated: moved to ~/.ssh/retired/ (kept, as the 12-12 rotation did), replaced,
# and its line removed from wam-nuc by key blob, so the old key stops working rather than lingering.
ssh "$HOST" 'set -e; mkdir -p ~/.ssh ~/.ssh/retired && chmod 700 ~/.ssh ~/.ssh/retired
k=~/.ssh/restore-wam-nuc
if [ -f "$k.pub" ] && ! grep -q "^ecdsa-sha2-nistp384 " "$k.pub"; then
  ts=$(date -u +%Y%m%dT%H%M%SZ); cp "$k.pub" ~/.ssh/retired/old.pub.tmp
  mv "$k" ~/.ssh/retired/restore-wam-nuc.$ts && mv "$k.pub" ~/.ssh/retired/restore-wam-nuc.$ts.pub
fi
[ -f "$k" ] || ssh-keygen -q -t ecdsa -b 384 -N "" -C "restore-host@$(hostname) (yanantin backups, read-only)" -f "$k"
cat "$k.pub"' > "$TMP/key.pub"
OLD="$(ssh "$HOST" 'cat ~/.ssh/retired/old.pub.tmp 2>/dev/null && rm -f ~/.ssh/retired/old.pub.tmp' | awk '{print $2}')"
NEW="$(awk '{print $2}' "$TMP/key.pub")"
# from= pins the key to the restore host's address (hamut'ay's custodian, 2026-12-15: tupay's line already does).
HOST_IP="$(ssh "$HOST" "hostname -I | awk '{print \$1}'")"
ssh wam-nuc "grep -qF '$NEW' ~/.ssh/authorized_keys || echo 'from=\"$HOST_IP\",command=\"/usr/bin/rrsync -ro /home/tony/backups/arango-objects\",restrict $(cat "$TMP/key.pub")' >> ~/.ssh/authorized_keys"
if [ -n "$OLD" ]; then
  ssh wam-nuc "cp ~/.ssh/authorized_keys ~/.ssh/authorized_keys.bak-restore-rotation && grep -vF '$OLD' ~/.ssh/authorized_keys.bak-restore-rotation > ~/.ssh/authorized_keys.new && mv ~/.ssh/authorized_keys.new ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
  echo "removed the retired restore key from wam-nuc's authorized_keys (backup: authorized_keys.bak-restore-rotation)"
fi
# Pin wam-nuc's host key: P-384 only. Refuse rather than fall back to the ed25519 host key.
HOSTPUB="$(ssh wam-nuc 'cat /etc/ssh/ssh_host_ecdsa_key.pub')"
case "$HOSTPUB" in
  ecdsa-sha2-nistp384\ *) ;;
  *) echo "wam-nuc's ECDSA host key isn't P-384 (${HOSTPUB%% *}); not pinning an EdDSA or P-256 key. Fix wam-nuc first." >&2; exit 1 ;;
esac
HOSTKEY="$(echo "$HOSTPUB" | awk -v r="$R" '{print r" "$1" "$2}')"
ssh "$HOST" "touch ~/.ssh/known_hosts; grep -qF '$HOSTKEY' ~/.ssh/known_hosts || echo '$HOSTKEY' >> ~/.ssh/known_hosts"

echo "== ArangoDB $VER (static, from $IMAGE)"
if ! ssh "$HOST" "[ -x /srv/restore/bin/arangodb-$VER/arangod ]"; then
  cid="$(docker create "$IMAGE")"
  mkdir -p "$TMP/arango"
  for p in /usr/sbin/arangod /usr/bin/arangorestore /usr/share/arangodb3; do docker cp -q "$cid:$p" "$TMP/arango/"; done
  docker rm "$cid" >/dev/null
  tar -C "$TMP/arango" -czf - . | ssh "$HOST" "mkdir -p /srv/restore/bin/arangodb-$VER && tar -C /srv/restore/bin/arangodb-$VER -xzf -"
fi

echo "== restore check and weekly timer"
scp -q "$HERE/restore-check-objects.sh" "$HOST:/srv/restore/bin/"
ssh "$HOST" 'chmod +x /srv/restore/bin/restore-check-objects.sh; mkdir -p ~/.config/systemd/user'
scp -q "$HERE"/systemd/restore-host/yanantin-restore-check{,-azure}.{service,timer} "$HOST:.config/systemd/user/"
ssh "$HOST" 'sudo -n loginctl enable-linger "$USER"; systemctl --user daemon-reload; systemctl --user enable --now yanantin-restore-check.timer yanantin-restore-check-azure.timer'

echo "== checks"
ssh "$HOST" "set -e; /srv/restore/bin/arangodb-$VER/arangod --version | head -1
rsync -e 'ssh -i ~/.ssh/restore-wam-nuc -o IdentitiesOnly=yes -o BatchMode=yes' $R:backup-log.jsonl /tmp/restore-probe.jsonl && echo 'read from wam-nuc: ok'
echo x > /tmp/restore-probe-w; ! rsync -e 'ssh -i ~/.ssh/restore-wam-nuc -o IdentitiesOnly=yes -o BatchMode=yes' /tmp/restore-probe-w $R:x 2>/dev/null && echo 'write to wam-nuc refused: ok'
for old in \$(ls ~/.ssh/retired/restore-wam-nuc.* 2>/dev/null | grep -v '\.pub\$'); do ! ssh -i \$old -o IdentitiesOnly=yes -o BatchMode=yes $R true 2>/dev/null && echo \"retired key \$(basename \$old) refused: ok\" || echo \"RETIRED KEY \$(basename \$old) STILL ACCEPTED\"; done
systemctl --user list-timers --no-pager | grep yanantin-restore-check
[ -f ~/.config/yanantin/backup-age.key ] && echo 'backup key: present' || echo 'backup key: MISSING (pipe it from a holder, or paste from RoboForm)'"
