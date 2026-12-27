#!/usr/bin/env python3
"""Claude Code PostToolUse hook: when a path isn't there, say where yanantin has seen that name.

2026-12-16. Tony's question "where is tupay-private?" was answered by hand while the index
already knew, and the same day the steward grepped a misremembered folder (fsgeek-ca for
fsgeek.ca) before reaching for find_objects. The 12-08 measure found instances rarely call
find_objects at all. Taking grep away would be wrong (only grep searches contents), so this
answers at the failure instead, as the stop hook does for deference: outside the model, at
the moment it happens.

Fires on Bash and Read. A "No such file or directory" in Bash's stderr or a failure's error (or a
Read of a missing file) names a path; its last component goes to `yanantin-find --where`. Silent when
nothing matches, the index is unreachable, or the lookup is slow. Never blocks.
"""

import json
import subprocess
import sys
import time
from pathlib import Path

FINDER = Path.home() / "projects/yanantin/.venv/bin/yanantin-find"
PHRASE = "No such file or directory"
MAX_NAMES, BUDGET = 2, 3.0  # seconds for all lookups together


def _path_on(line: str) -> str:
    """The path a single diagnostic line names, or "".

    Two shapes: `prog: [ctx: ]PATH: No such file or directory` (shells, coreutils; the path is the
    last ': '-separated field before the phrase, spaces and all) and Python's
    `... No such file or directory: 'PATH'`.
    """
    before, _, after = line.partition(PHRASE)
    after = after.strip()
    if after.startswith(":"):
        path = after[1:].strip()
    elif before.rstrip().endswith(":"):
        path = before.rstrip()[:-1].rsplit(": ", 1)[-1]
    else:
        return ""
    path = path.strip()
    if len(path) >= 2 and path[-1] in "'\"" and path[-1] in path[:-1]:
        path = path[path[:-1].rindex(path[-1]) + 1:-1]  # ls: cannot access 'PATH', find: 'PATH'
    return path


def _diagnostics(event: dict) -> str:
    """Only what a tool said went wrong: Bash's stderr and a failure's error, never a file's contents."""
    parts = [str(event.get("error", ""))]
    response = event.get("tool_response")
    if event.get("tool_name") == "Bash" and isinstance(response, dict):
        parts.append(str(response.get("stderr", "")))
    return "\n".join(parts)


def missing_names(event: dict) -> list[str]:
    """Last path components named as missing, in order, without repeats."""
    text = _diagnostics(event)
    paths = [_path_on(line) for line in text.splitlines() if PHRASE in line]
    response = event.get("tool_response")
    if event.get("tool_name") == "Read" and (
            event.get("hook_event_name") == "PostToolUseFailure"
            or (isinstance(response, str) and response.strip().startswith("File does not exist"))):
        paths.append(event.get("tool_input", {}).get("file_path", ""))
    names = []
    for p in paths:
        name = p.rstrip("/").rsplit("/", 1)[-1]
        if len(name) >= 3 and name not in names:  # 1-2 character names are noise, not questions
            names.append(name)
    return names[:MAX_NAMES]


def main() -> None:
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    deadline, hints = time.monotonic() + BUDGET, []
    for name in missing_names(event):
        left = deadline - time.monotonic()
        if left <= 0.2:
            break
        try:
            out = subprocess.run([str(FINDER), f"--where={name}"], capture_output=True, text=True, timeout=left)
        except (OSError, subprocess.TimeoutExpired):
            break
        if out.returncode == 0 and out.stdout.strip():
            hints.append(out.stdout.strip())
    if hints:
        context = "That path isn't there, but the yanantin index has seen the name:\n" + "\n".join(hints)
        print(json.dumps({"hookSpecificOutput": {"hookEventName": event.get("hook_event_name", "PostToolUse"),
                                                 "additionalContext": context}}))


if __name__ == "__main__":
    main()
