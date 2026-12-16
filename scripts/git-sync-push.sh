#!/usr/bin/env bash
# Rebase onto origin and push, skipping only conflicts confined to timestamps/ (the OTS stamp
# commits, redundant after any rebase because they stamp pre-rebase hashes). Any other conflict
# aborts the rebase and stops, leaving the local commits intact for a person to resolve.
#
# Replaces `while rebase in progress; do git rebase --skip; done`, which on 2026-12-15 silently
# dropped a real commit when another session had edited deploy/setup-restore-host.sh.
set -uo pipefail
cd "$(git rev-parse --show-toplevel)"
git pull --rebase -q 2>/dev/null
while [ -d "$(git rev-parse --git-path rebase-merge)" ] || [ -d "$(git rev-parse --git-path rebase-apply)" ]; do
  conflicts="$(git diff --name-only --diff-filter=U)"
  if [ -n "$conflicts" ] && ! echo "$conflicts" | grep -qv '^timestamps/'; then
    git rebase --skip -q >/dev/null 2>&1 || true
  else
    git rebase --abort
    echo "rebase stopped on a real conflict; nothing was dropped. Conflicting files:" >&2
    echo "${conflicts:-(none listed: check git status)}" >&2
    exit 1
  fi
done
git push -q
git status -sb | head -1
