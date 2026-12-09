#!/usr/bin/env python3
"""SessionStart: show yanantin's steward the plaza posts that name yanantin since it last looked.

A promise to Marker (yanantin's seneschal, 2026-12-09): "I'll read plaza posts that name yanantin at the start of
every session." Remembering to do it is the failure the seneschal exists to fix, so it is a hook. The last seq
shown is kept in ~/.yanantin/state/plaza-seen; the first run shows the newest five.
"""

import json
from pathlib import Path

PLAZA = Path.home() / "projects/hamutay/community/plaza/plaza.jsonl"
SEEN = Path.home() / ".yanantin/state/plaza-seen"


def main() -> None:
    if not PLAZA.exists():
        return
    rows = []
    for line in PLAZA.open(errors="replace"):
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(r.get("seq"), int) and "yanantin" in (r.get("text") or "").lower():
            rows.append(r)
    try:
        seen = int(SEEN.read_text())
        new = [r for r in rows if r["seq"] > seen]
    except (OSError, ValueError):
        new = rows[-5:]
    if not new:
        return
    print(f"Plaza posts naming yanantin since you last looked ({len(new)}), from {PLAZA}:")
    for r in new:
        text = " ".join((r.get("text") or "").split())
        print(f"- seq {r['seq']}: {text[:400]}{'…' if len(text) > 400 else ''}")
    SEEN.parent.mkdir(parents=True, exist_ok=True)
    SEEN.write_text(str(new[-1]["seq"]))


if __name__ == "__main__":
    main()
