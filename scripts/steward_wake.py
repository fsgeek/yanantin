#!/usr/bin/env python3
"""Wake a yanantin steward session for the oldest overdue register item (2026-12-29).

Tony, 2026-12-24, on register items that slipped because no session was open: "The very problem
we built the Hamut'ay loop to solve." hamut'ay's custodian answered (docs/requests/2026-12-24-
from-hamutay-a-steward-wake-modelled-on-the-loop.md): a unit of yanantin's own, modelled on the
heartbeat, not inside the residents' loop. Its discipline is copied here:

- One wake a day at most (the ledger is checked), with a turn cap. A day already used is a
  recorded rest, not a silent stop.
- An append-only record: docs/steward-wakes.jsonl, one line per run (rest, nothing overdue, or a
  wake with its item, exit status, duration, turns and cost as claude reports them).
- No irreversible action: the session may commit locally but `git push` and `rm` are disallowed;
  it reports in the register and in a docs/requests note, where Tony and Marker look.
- The login token is passed only to this process, as CLAUDE_CODE_OAUTH_TOKEN, read from
  ~/.config/yanantin/anthropic.env. Never ANTHROPIC_API_KEY (that variable once billed Tony ~$500).

Overdue: an Open row whose due cell starts with a date before today and whose "waiting on" cell
starts with "steward", or with "time" (a timed item becomes the steward's once its date passes).

    uv run python scripts/steward_wake.py --dry-run          # say what it would do
    uv run python scripts/steward_wake.py                    # the timer's call
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
REGISTER = REPO / "docs" / "commitments.md"
LEDGER = REPO / "docs" / "steward-wakes.jsonl"
TOKEN_FILE = Path.home() / ".config" / "yanantin" / "anthropic.env"
MAX_TURNS = 60
DATE = re.compile(r"^(\d{4}-\d{2}-\d{2})")


def open_rows(text: str) -> list[dict]:
    """The Open table's rows as {id, commitment, made, due, waiting}."""
    section = text.split("## Open", 1)[1].split("## Closed", 1)[0]
    rows = []
    for line in section.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split(" | ")]
        if len(cells) < 6 or cells[0] in ("id", "") or set(cells[0]) <= {"-"}:
            continue
        rows.append({"id": cells[0], "commitment": cells[1], "made": cells[2], "due": cells[3],
                     "waiting": cells[4]})
    return rows


def overdue(rows: list[dict], today: date) -> list[dict]:
    """Rows past their date that only a steward can move, oldest due first."""
    found = []
    for row in rows:
        m = DATE.match(row["due"])
        waiting = row["waiting"].lower()
        if m and date.fromisoformat(m.group(1)) < today and (
                waiting.startswith("steward") or waiting.startswith("time")):
            found.append({**row, "due_date": m.group(1)})
    return sorted(found, key=lambda r: (r["due_date"], r["id"]))


def woke_today(ledger_lines: list[str], today: date) -> bool:
    """Whether the ledger already holds a wake (not a rest or a no-op) for today (UTC)."""
    for line in ledger_lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if entry.get("outcome") == "woke" and entry.get("started", "").startswith(today.isoformat()):
            return True
    return False


def token() -> str:
    for line in TOKEN_FILE.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            return line.split("=", 1)[1].strip().strip("'\"")
    raise SystemExit(f"no token in {TOKEN_FILE}")


def prompt(item: dict) -> str:
    return (
        "You are woken unattended as yanantin's steward, by scripts/steward_wake.py, for one overdue "
        f"register item: `{item['id']}` (due {item['due_date']}; waiting on: {item['waiting']}).\n\n"
        f"The item: {item['commitment']}\n\n"
        "First read docs/commitments.md and recall() the latest memories. Then do the work this item "
        "needs, or as much of it as is safe and reversible in one session. Rules for an unattended wake: "
        "commit locally but never push; delete nothing; change no keys, credentials, timers or services; "
        "touch no other project's files except a note in its docs/requests. If the item needs Tony or "
        "another project, say so instead of guessing. Before you stop: update the item's register row "
        "(state, or a new date with the reason), and write docs/requests/"
        f"{date.today().isoformat()}-steward-wake-{item['id']}.md saying what you did, what you didn't, "
        "and why, for Tony and Marker. Commit those too."
    )


def append(entry: dict) -> None:
    with LEDGER.open("a") as f:
        f.write(json.dumps(entry, sort_keys=True) + "\n")
    print(json.dumps(entry, sort_keys=True))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="report the item it would wake for; run nothing")
    ap.add_argument("--today", help="ISO date to judge 'overdue' against (testing)")
    args = ap.parse_args()
    today = date.fromisoformat(args.today) if args.today else datetime.now(timezone.utc).date()
    started = datetime.now(timezone.utc).isoformat()
    items = overdue(open_rows(REGISTER.read_text()), today)
    base = {"started": started, "overdue": [i["id"] for i in items]}
    if args.dry_run:
        print(json.dumps({**base, "would_wake_for": items[0]["id"] if items else None}))
        return 0
    if not items:
        append({**base, "outcome": "nothing overdue"})
        return 0
    if woke_today(LEDGER.read_text().splitlines() if LEDGER.exists() else [], today):
        append({**base, "outcome": "rest: already woke today"})
        return 0
    item = items[0]
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    env["CLAUDE_CODE_OAUTH_TOKEN"] = token()
    t0 = time.monotonic()
    proc = subprocess.run(
        ["claude", "-p", prompt(item), "--output-format", "json", "--max-turns", str(MAX_TURNS),
         "--permission-mode", "acceptEdits",
         "--allowedTools", "Bash Read Edit Write Grep Glob mcp__qhaway__recall mcp__qhaway__remember "
                           "mcp__khipumaq__search mcp__khipumaq__recall mcp__yanantin__find_objects",
         "--disallowedTools", "Bash(git push:*) Bash(rm:*) Bash(systemctl:*) Bash(docker rm:*)"],
        cwd=REPO, env=env, capture_output=True, text=True, timeout=3 * 3600)
    try:
        out = json.loads(proc.stdout)
    except ValueError:
        out = {}
    append({**base, "outcome": "woke", "item": item["id"], "exit": proc.returncode,
            "seconds": round(time.monotonic() - t0), "turns": out.get("num_turns"),
            "cost_usd": out.get("total_cost_usd"), "subtype": out.get("subtype"),
            "stderr_tail": proc.stderr[-300:] if proc.returncode else ""})
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main())
