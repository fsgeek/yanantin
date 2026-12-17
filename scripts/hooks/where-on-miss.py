#!/usr/bin/env python3
"""Claude Code PostToolUse hook: when a path isn't there, say where yanantin has seen that name.

2026-12-16. Tony's question "where is tupay-private?" was answered by hand while the index
already knew, and the same day the steward grepped a misremembered folder (fsgeek-ca for
fsgeek.ca) before reaching for find_objects. The 12-08 measure found instances rarely call
find_objects at all. Taking grep away would be wrong (only grep searches contents), so this
answers at the failure instead, as the stop hook does for deference: outside the model, at
the moment it happens.

Fires on Bash and Read. Any "No such file or directory" in the tool's result (or a Read of a
missing file) names a path; its last component goes to `yanantin-find --where`. Silent when
nothing matches, the index is unreachable, or the lookup is slow. Never blocks.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

FINDER = Path.home() / "projects/yanantin/.venv/bin/yanantin-find"
MISSING = re.compile(r"""(?:'([^']+)'|"([^"]+)"|([^\s:'"]+)): No such file or directory""")
MAX_NAMES, TIMEOUT = 2, 3


def missing_names(event: dict) -> list[str]:
    """Last path components named as missing in a tool result, in order, without repeats."""
    text = json.dumps(event.get("tool_response", "")) + " " + str(event.get("error", ""))
    paths = [next(g for g in m.groups() if g) for m in MISSING.finditer(text.replace("\\n", "\n"))]
    if event.get("tool_name") == "Read" and re.search(r"does not exist|no such file", text, re.I):
        paths.append(event.get("tool_input", {}).get("file_path", ""))
    names = []
    for p in paths:
        name = p.rstrip("/").rsplit("/", 1)[-1]
        if len(name) >= 3 and name not in (".", "..") and name not in names:
            names.append(name)
    return names[:MAX_NAMES]


def main() -> None:
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    hints = []
    for name in missing_names(event):
        try:
            out = subprocess.run([str(FINDER), "--where", name], capture_output=True, text=True, timeout=TIMEOUT)
        except (OSError, subprocess.TimeoutExpired):
            return
        if out.returncode == 0 and out.stdout.strip():
            hints.append(out.stdout.strip())
    if hints:
        context = "That path isn't there, but the yanantin index has seen the name:\n" + "\n".join(hints)
        print(json.dumps({"hookSpecificOutput": {"hookEventName": event.get("hook_event_name", "PostToolUse"),
                                                 "additionalContext": context}}))


if __name__ == "__main__":
    main()
