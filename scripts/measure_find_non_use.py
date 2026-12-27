#!/usr/bin/env python3
"""Measure whether instances use the find tool or keep reaching for the shell.

The instrument for predictions/2026-11-09-find-non-use-claude.md; its
definitions are that page's, and it was tested on synthetic transcripts only
before any real window was measured. Run it when the pre-registration's due
condition holds (100 find calls in the after window, or 2026-12-07):

    uv run python scripts/measure_find_non_use.py            # JSON on stdout

It is also the instrument for predictions/2026-12-24-where-on-miss-claude.md
(`measure_window`, below the 2026-11-09 code, which it leaves as it was); run
that on or after 2027-01-08:

    uv run python scripts/measure_find_non_use.py --window A
    uv run python scripts/measure_find_non_use.py --window B
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import types
from datetime import datetime
from pathlib import Path

FIND_TOOL = "mcp__yanantin__find_objects"
CUTOFF = "2026-11-09T19:34:00Z"
BEFORE_START = "2026-10-12T19:34:00Z"
EXCLUDE = {"d02f77a0"}  # the steward's own session that built the tool
FOLLOW = 5  # tool calls after a find call that count as "next"

_FILE_LOCATION = [
    re.compile(r"\bfind\b[^|;&]*\s-(?:i?name|i?path|regex)\b"),
    re.compile(r"(?:^|[\s;&|(])p?locate\s"),
    re.compile(r"(?:^|[\s;&|(])(?:fd|fdfind)\s"),
    re.compile(r"\brg\b[^|;&]*\s(?:--files\b|-g\b|--glob\b)"),
]
_REDIRECT = re.compile(r"\d*>>?\s*\S+")


def is_file_location(command: str) -> bool:
    return any(p.search(command) for p in _FILE_LOCATION)


def _segments(command: str) -> list[list[str]]:
    out = []
    for piece in re.split(r"&&|\|\||[;|]", _REDIRECT.sub(" ", command)):
        try:
            out.append(shlex.split(piece))
        except ValueError:
            out.append(piece.split())
    return [s for s in out if s]


def _roots(tokens: list[str]) -> list[str] | None:
    """Search roots of one command segment, or None when it is not a file-location tool."""
    cmd = tokens[0].rsplit("/", 1)[-1]
    rest = tokens[1:]
    if cmd == "find":
        roots = []
        for t in rest:
            if t.startswith("-") or t in ("(", "!"):
                break
            roots.append(t)
        return roots or ["."]
    if cmd in ("fd", "fdfind"):
        positional = [t for t in rest if not t.startswith("-")]
        return positional[1:] or ["."]
    if cmd == "rg":
        positional, skip = [], False
        for t in rest:
            if skip:
                skip = False
                continue
            if t in ("-g", "--glob", "-t", "--type", "-e", "--regexp"):
                skip = True
                continue
            if not t.startswith("-"):
                positional.append(t)
        listing = "--files" in rest
        return (positional if listing else positional[1:]) or ["."]
    return None


def outside_scope(command: str, cwd: str) -> bool:
    if re.search(r"(?:^|\s)ssh\s", command) or re.search(r"(?:^|[\s;&|(])p?locate\s", command):
        return True
    home = os.path.expanduser("~")
    for tokens in _segments(command):
        roots = _roots(tokens)
        if roots is None:
            continue
        for root in roots:
            expanded = re.sub(r"^(?:~|\$HOME|\$\{HOME\})", home, root)
            if not expanded.startswith("/"):
                continue  # relative: under the cwd
            path = os.path.normpath(expanded)
            if not (path == cwd or path.startswith(cwd.rstrip("/") + "/")):
                return True
    return False


def _text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(c.get("text", "") for c in content if isinstance(c, dict))
    return ""


def _read_session(path: Path) -> dict | None:
    """One transcript as a session.

    Besides the calls and result texts the 2026-11-09 measures use, it keeps for the 2026-12-24
    measures: `outcomes`, each tool_use_id's (is_error, the record's `toolUseResult`); and `hints`,
    the `hook_additional_context` attachments as (tool_use_id they follow, joined content text),
    once per attachment uuid. An attachment's `toolUseID` names its call; without one, the hint
    follows the last tool call recorded before it.
    """
    calls, results, seen = [], {}, set()
    outcomes, hints, seen_hints = {}, [], set()
    first = last = cwd = sid = None
    sidechain = "subagents" in path.parts
    for line in path.open(errors="replace"):
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        ts = e.get("timestamp")
        if ts:
            first = first or ts
            last = ts
        cwd = cwd or e.get("cwd")
        sid = sid or e.get("sessionId")
        sidechain = sidechain or bool(e.get("isSidechain"))
        att = e.get("attachment")
        if isinstance(att, dict) and att.get("type") == "hook_additional_context" \
                and e.get("uuid") not in seen_hints:
            seen_hints.add(e.get("uuid"))
            content = att.get("content")
            text = "\n".join(content) if isinstance(content, list) else str(content or "")
            hints.append((att.get("toolUseID") or (calls[-1][0] if calls else None), text))
        for c in (e.get("message") or {}).get("content") or []:
            if not isinstance(c, dict):
                continue
            if c.get("type") == "tool_use" and c.get("id") not in seen:
                seen.add(c.get("id"))
                calls.append((c.get("id"), c.get("name"), c.get("input") or {}))
            elif c.get("type") == "tool_result":
                results[c.get("tool_use_id")] = _text(c.get("content"))
                outcomes[c.get("tool_use_id")] = (bool(c.get("is_error")), e.get("toolUseResult"))
    if first is None:
        return None
    return {"id": sid or path.stem, "first": first, "last": last, "cwd": cwd or "/",
            "sidechain": sidechain, "calls": calls, "results": results,
            "path": str(path), "outcomes": outcomes, "hints": hints}


def _shell_outside(call, cwd) -> bool:
    _, name, inp = call
    command = inp.get("command", "") if name == "Bash" else ""
    return bool(command) and is_file_location(command) and outside_scope(command, cwd)


def measure(dirs, *, cutoff=CUTOFF, before_start=BEFORE_START, exclude=EXCLUDE) -> dict:
    windows = {"after": [], "before": []}
    for d in dirs:
        for path in Path(d).rglob("*.jsonl"):
            s = _read_session(path)
            if s is None or any(str(s["id"]).startswith(x) for x in exclude):
                continue
            if s["first"] >= cutoff:
                windows["after"].append(s)
            elif s["first"] >= before_start and s["last"] < cutoff:
                windows["before"].append(s)
    out = {}
    for name, sessions in windows.items():
        finds = shell = fallback = with_hits = used = 0
        for s in sessions:
            calls = s["calls"]
            for i, call in enumerate(calls):
                if _shell_outside(call, s["cwd"]):
                    shell += 1
                if call[1] != FIND_TOOL:
                    continue
                finds += 1
                nxt = calls[i + 1:i + 1 + FOLLOW]
                if any(_shell_outside(c, s["cwd"]) for c in nxt):
                    fallback += 1
                try:
                    hits = json.loads(s["results"].get(call[0], "") or "{}").get("hits") or []
                except json.JSONDecodeError:
                    hits = []
                if hits:
                    with_hits += 1
                    paths = {h[3] for h in hits} | {os.path.dirname(h[3]) for h in hits}
                    if any(p and p in json.dumps(c[2]) for c in nxt for p in paths):
                        used += 1
        out[name] = {
            "sessions": len(sessions),
            "subagent_sessions": sum(s["sidechain"] for s in sessions),
            "find_calls": finds,
            "shell_outside": shell,
            "M1_non_use": round(shell / (shell + finds), 3) if shell + finds else None,
            "M2_fallback": round(fallback / finds, 3) if finds else None,
            "M3_use": round(used / with_hits, 3) if with_hits else None,
        }
    return out


# --- predictions/2026-12-24-where-on-miss-claude.md: added; nothing above changes for it ---

WINDOWS = {  # (start: first line at or after, until: last line before)
    "A": ("2026-12-17T04:21:25Z", "2027-01-08T00:00:00Z"),
    "B": ("2026-11-09T19:34:00Z", "2026-12-17T04:21:25Z"),
}
WHERE_EXCLUDE = {"bf27ac4e-3d02-47e2-a7ab-d0b1b3106f80"}  # the steward who pre-registered, and its subagents
STEWARDS = {"42455b62", "a4d62880"}  # yanantin's stewards named by the 12-08 result; add more with --steward
HOOK_COMMIT = "8f73bbe9"
HINT_PREFIX = "That path isn't there, but the yanantin index has seen the name"
_missing_names = None


HOOK_PIN = Path(__file__).resolve().parent / "measure_pins" / f"where_on_miss_{HOOK_COMMIT}.py"
HOOK_BLOB = "09f7a060b49c3a8aeca2901f7dd08f36c7081adc"  # git rev-parse 8f73bbe9:scripts/hooks/where-on-miss.py


def missing_names(event: dict) -> list[str]:
    """`missing_names()` from scripts/hooks/where-on-miss.py as of commit 8f73bbe9, never the working tree.

    Read from a frozen copy (scripts/measure_pins/), checked byte for byte against that commit's git blob
    hash before use, so it needs no git history: CI's shallow clone has none (2026-12-27). Run once, as a
    module of its own.
    """
    global _missing_names
    if _missing_names is None:
        source = HOOK_PIN.read_bytes()
        blob = hashlib.sha1(b"blob %d\0" % len(source) + source).hexdigest()
        if blob != HOOK_BLOB:
            raise RuntimeError(f"{HOOK_PIN} is not where-on-miss.py as of {HOOK_COMMIT} (blob {blob})")
        module = types.ModuleType(f"where_on_miss_{HOOK_COMMIT}")
        exec(compile(source, f"where-on-miss.py@{HOOK_COMMIT}", "exec"), module.__dict__)
        _missing_names = module.missing_names
    return _missing_names(event)


def hook_event(name: str, inp: dict, result_text: str, is_error: bool, tool_use_result) -> dict:
    """The hook's input rebuilt from a transcript's call and result.

    A result with is_error is a PostToolUseFailure whose `error` is the result's text; any other is
    a PostToolUse whose `tool_response` is the record's `toolUseResult` (Bash: a dict with
    `stderr`; a Read of a missing file: a string starting "File does not exist").
    """
    event = {"tool_name": name, "tool_input": inp}
    if is_error:
        return event | {"hook_event_name": "PostToolUseFailure", "error": result_text}
    return event | {"hook_event_name": "PostToolUse", "tool_response": tool_use_result}


def is_miss(session: dict, call) -> bool:
    """A Bash or Read call whose result makes the 8f73bbe9 `missing_names()` return at least one name."""
    tid, name, inp = call
    if name not in ("Bash", "Read") or tid not in session["outcomes"]:
        return False
    is_error, tool_use_result = session["outcomes"][tid]
    return bool(missing_names(hook_event(name, inp, session["results"].get(tid, ""), is_error, tool_use_result)))


def hint_paths(text: str) -> list[str]:
    """The paths a hint shows: its indented `  MACHINE  PATH` lines (where_hint's format), not `  (N more)`."""
    out = []
    for line in text.splitlines():
        if line.startswith("  ") and not line.startswith("  ("):
            parts = line.split(None, 1)
            if len(parts) == 2:
                out.append(parts[1])
    return out


def hint_used(paths: list[str], nxt) -> bool:
    """One of the calls `nxt` has an input containing a shown path or a path under its directory.

    A path shown as `~/...` matches in that form or with the home directory written out. "Under
    its directory" means the directory followed by "/"; when that directory is `/` or the home
    directory it is not used, since nearly every path is under it.
    """
    home = os.path.expanduser("~")
    needles = set()
    for p in paths:
        for q in {p, re.sub(r"^~(?=/)", home, p)}:
            needles.add(q)
            d = os.path.dirname(q)
            if d not in ("", "/", "~", home):
                needles.add(d + "/")
    return any(n in json.dumps(c[2], ensure_ascii=False) for c in nxt for n in needles)


def _matches(s: dict, ids) -> bool:
    return any(str(s["id"]).startswith(x) or any(part.startswith(x) for part in Path(s["path"]).parts)
               for x in ids)


def _stamp(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def _window_measures(sessions: list[dict]) -> dict:
    finds = shell = misses = hinted = hints = used = unsettled = orphan = 0
    per_session = []
    for s in sessions:
        calls, s_finds, s_shell = s["calls"], 0, 0
        index = {c[0]: i for i, c in enumerate(calls)}
        miss_ids = set()
        for call in calls:
            if _shell_outside(call, s["cwd"]):
                s_shell += 1
            if call[1] == FIND_TOOL:
                s_finds += 1
            if is_miss(s, call):
                miss_ids.add(call[0])
        finds, shell, misses = finds + s_finds, shell + s_shell, misses + len(miss_ids)
        if s_finds + s_shell:
            per_session.append({"session": s["path"], "shell_outside": s_shell, "find_calls": s_finds,
                                "M1": round(s_shell / (s_shell + s_finds), 3)})
        hinted_ids = set()
        for tid, text in s["hints"]:
            if not text.startswith(HINT_PREFIX):
                continue
            if tid not in miss_ids:
                orphan += 1
                continue
            hinted_ids.add(tid)
            hints += 1
            nxt = calls[index[tid] + 1:index[tid] + 1 + FOLLOW]
            used += hint_used(hint_paths(text), nxt)
            unsettled += any(_shell_outside(c, s["cwd"]) for c in nxt)
        hinted += len(hinted_ids)
    ratio = lambda a, b: round(a / b, 3) if b else None  # noqa: E731
    return {
        "sessions": len(sessions),
        "subagent_sessions": sum(s["sidechain"] for s in sessions),
        "find_calls": finds,
        "shell_outside": shell,
        "M1_non_use": ratio(shell, shell + finds),
        "M1_per_session": sorted(per_session, key=lambda r: r["session"]),
        "misses": misses,
        "H1_misses_per_session": ratio(misses, len(sessions)),
        "misses_hinted": hinted,
        "H2_hinted": ratio(hinted, misses),
        "hints": hints,
        "hints_used": used,
        "H3_used": ratio(used, hints),
        "hints_then_shell_outside": unsettled,
        "H4_unsettled": ratio(unsettled, hints),
        "hints_not_after_a_miss": orphan,
    }


def measure_window(dirs, *, start: str, until: str, exclude=WHERE_EXCLUDE, stewards=STEWARDS) -> dict:
    """The 2026-12-24 measures over sessions whose first line is at or after `start` and last line before `until`.

    Sessions spanning either bound are left out, as are sessions whose id, or a path component
    (a subagent's parent directory), starts with an `exclude` entry. Every transcript is its own
    session in the per-session list, subagents included. Returns the window and the measures for
    "all" sessions and for "non_steward" ones (no id or path component starting with a `stewards`
    entry):

    - find_calls (F), shell_outside and M1_non_use: counted as in `measure`, with M1_per_session
      listing each transcript that has a find or outside-scope shell call;
    - H1_misses_per_session: misses ÷ sessions;
    - H2_hinted: misses with at least one hint ÷ misses. A hint is a hook_additional_context
      attachment starting with HINT_PREFIX that follows a miss; one following any other call is
      counted in hints_not_after_a_miss and nowhere else;
    - H3_used: hints whose paths are used (`hint_used`) in the next FOLLOW tool calls ÷ hints;
    - H4_unsettled: hints followed within FOLLOW tool calls by an outside-scope file-location shell
      call ÷ hints.

    A ratio with a zero denominator is None.
    """
    lo, hi = _stamp(start), _stamp(until)
    sessions = []
    for d in dirs:
        for path in Path(d).rglob("*.jsonl"):
            s = _read_session(path)
            if s is None or _matches(s, exclude):
                continue
            if _stamp(s["first"]) >= lo and _stamp(s["last"]) < hi:
                sessions.append(s)
    return {"window": {"start": start, "until": until},
            "all": _window_measures(sessions),
            "non_steward": _window_measures([s for s in sessions if not _matches(s, stewards)])}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Without --window or --until: the 2026-11-09 measure, unchanged.")
    ap.add_argument("dirs", nargs="*", default=[os.path.expanduser("~/.claude/projects")])
    ap.add_argument("--window", choices=sorted(WINDOWS), help="a 2026-12-24 window's bounds")
    ap.add_argument("--cutoff", help="first line at or after this (overrides the window's start)")
    ap.add_argument("--until", help="last line before this (overrides the window's end)")
    ap.add_argument("--exclude", action="append", default=[], help="a session id (prefix) to leave out")
    ap.add_argument("--steward", action="append", default=[], help="a steward session id (prefix)")
    args = ap.parse_args()
    if args.window is None and args.until is None:
        print(json.dumps(measure(args.dirs), indent=1))
    else:
        start, until = WINDOWS.get(args.window, (None, None))
        start, until = args.cutoff or start, args.until or until
        if start is None or until is None:
            ap.error("a window needs both a start (--window or --cutoff) and --until")
        print(json.dumps(measure_window(args.dirs, start=start, until=until,
                                        exclude=WHERE_EXCLUDE | set(args.exclude),
                                        stewards=STEWARDS | set(args.steward)), indent=1))
