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


NOTES_SEEN = Path.home() / ".yanantin/state/notes-seen"
PROJECTS = Path.home() / "projects"


def notes() -> None:
    """Notes addressed to yanantin, wherever kin wrote them (2026-12-11).

    Kin use at least three routes: yanantin's own docs/requests/ ("from-<kin>-..."), their own repo's
    docs/requests/ or docs/ ("to-yanantin", "reply-to-yanantin", ...), and the plaza (above). Tessera's 12-03
    review sat unread for eight days in its own folder. A note counts as read once this hook has shown it; the
    first run marks everything before 2026-12-01 (earlier stewards' time) as read.
    """
    found = sorted({p for p in PROJECTS.glob("yanantin/docs/requests/*from-*.md")}
                   | {p for pat in ("*/docs/requests/*to-yanantin*.md", "*/docs/*to-yanantin*.md")
                      for p in PROJECTS.glob(pat) if not p.parts[len(PROJECTS.parts)].startswith("tupay-")})
    first = not NOTES_SEEN.exists()
    seen = set() if first else set(NOTES_SEEN.read_text().splitlines())
    new = [p for p in found if str(p) not in seen and not (first and p.name[:10] < "2026-12-01")]
    if new:
        print(f"Notes addressed to yanantin, not yet shown ({len(new)}):")
        for p in new:
            print(f"- {p.relative_to(PROJECTS)}")
    NOTES_SEEN.parent.mkdir(parents=True, exist_ok=True)
    NOTES_SEEN.write_text("\n".join(sorted(seen | {str(p) for p in found})) + "\n")


if __name__ == "__main__":
    main()
    notes()
