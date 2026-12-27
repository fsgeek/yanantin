"""Synthetic transcripts for the 2026-12-24 where-on-miss pre-registration."""

# The page fixes the follow-up window at five calls in the same session.
# Test that number literally, including both sides of the boundary.
import importlib.util
import json
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "measure_find_non_use", Path(__file__).parents[2] / "scripts" / "measure_find_non_use.py")
m = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m)

START = "2026-12-17T04:21:25Z"
UNTIL = "2027-01-08T00:00:00Z"
MID = "2026-12-20T12:00:00Z"
HINT = ("That path isn't there, but the yanantin index has seen the name:\n"
        "yanantin: 2 named notes.md (2 pop-os)\n"
        "  pop-os               ~/projects/p/notes.md\n"
        "  wam-nuc              /srv/backup/notes.md\n  (5 more)")
DIAG = "cat: /w/notes.md: No such file or directory"
READ_ERROR = "File does not exist. Note: your current working directory is /w."


def _call(tid, name, inp, text="", raw=None, error=False):
    use = {"type": "tool_use", "id": tid, "name": name, "input": inp}
    result = {"type": "tool_result", "tool_use_id": tid, "content": text, "is_error": error}
    return [
        {"type": "assistant", "message": {"role": "assistant", "content": [use]}},
        {"type": "user", "toolUseResult": raw if raw is not None else text,
         "message": {"role": "user", "content": [result]}},
    ]


def _bash(tid, cmd="pwd", stdout="", stderr="", error=False):
    text = ("Exit code 1\n" if error else "") + stdout + stderr
    raw = "Error: " + text if error else {
        "stdout": stdout, "stderr": stderr, "interrupted": False, "isImage": False}
    return _call(tid, "Bash", {"command": cmd}, text, raw, error)


def _read(tid, path="/w/notes.md", error=False):
    text = READ_ERROR if error else "contents"
    return _call(tid, "Read", {"file_path": path}, text, "Error: " + text if error else text, error)


def _hint(uuid, tid=None, text=HINT):
    att = {"type": "hook_additional_context", "content": [text], "hookName": "PostToolUse:Bash",
           "hookEvent": "PostToolUse"}
    if tid is not None:
        att["toolUseID"] = tid
    return {"type": "attachment", "uuid": uuid, "attachment": att}


def _session(root, sid, records, *, agent=None, first=MID, last=MID):
    path = root / sid / "subagents" / f"agent-{agent}.jsonl" if agent else root / f"{sid}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [dict(r, cwd="/w", sessionId=sid, isSidechain=bool(agent),
                  timestamp=last if i == len(records) - 1 else first)
             for i, r in enumerate(records)]
    path.write_text("\n".join(map(json.dumps, lines)))
    return path


def _window(root, **kwargs):
    return m.measure_window([root], start=START, until=UNTIL, **kwargs)


@pytest.mark.parametrize("first,last,included", [
    ("2026-12-17T04:21:25.000Z", MID, True),
    ("2026-12-17T04:21:24.999Z", MID, False),
    (MID, "2027-01-07T23:59:59.999Z", True),
    (MID, "2027-01-08T00:00:00.000Z", False),
    (MID, "2027-01-08T00:00:00.001Z", False),
])
def test_window_uses_first_and_last_record(tmp_path, first, last, included):
    _session(tmp_path, "bounds", _bash("b"), first=first, last=last)
    assert _window(tmp_path)["all"]["sessions"] == int(included)


def test_population_and_legacy_measures(tmp_path):
    shell = _bash("b", "find / -name notes.md")
    find = _call("f", "mcp__yanantin__find_objects", {"name": "notes.md"}, '{"total_matched":0}')
    main = _session(tmp_path, "regular", shell + find)
    sub = _session(tmp_path, "regular", shell, agent="one")
    steward = _session(tmp_path, "steward-seat", find)
    legacy = m.measure([tmp_path], cutoff=START, exclude=set())["after"]
    _session(tmp_path, "excluded-seat", shell)
    _session(tmp_path, "excluded-seat", find, agent="two")
    report = _window(tmp_path, exclude={"excluded"}, stewards={"steward"})
    all_sessions = report["all"]
    for key in ("find_calls", "shell_outside", "M1_non_use"):
        assert all_sessions[key] == legacy[key]
    assert all_sessions["sessions"] == 3
    assert report["non_steward"]["sessions"] == 2
    assert report["non_steward"]["find_calls"] == 1
    for group, expected in [(all_sessions, {main: 0.5, sub: 1, steward: 0}),
                            (report["non_steward"], {main: 0.5, sub: 1})]:
        rows = group["M1_per_session"]
        assert len(rows) == len(expected)
        assert {Path(row["session"]): row["M1"] for row in rows} == expected


@pytest.mark.parametrize("records,miss", [
    (_bash("b", stderr=DIAG), True),
    (_bash("b", stderr=DIAG, error=True), True),
    (_read("r", error=True), True),
    (_call("e", "Edit", {"file_path": "/w/notes.md"}, DIAG, "Error: " + DIAG, True), False),
    (_bash("b", stdout=DIAG), False),
    (_bash("b", stderr=DIAG.replace("notes.md", "xy")), False),
])
def test_miss_from_transcript(tmp_path, records, miss):
    session = m._read_session(_session(tmp_path, "miss", records))
    assert m.is_miss(session, session["calls"][0]) is miss


@pytest.mark.parametrize("error", [True, False])
def test_hook_event(error):
    records = _bash("b", "cat notes.md", stderr=DIAG, error=error)
    result = records[1]["message"]["content"][0]
    raw = records[1]["toolUseResult"]
    inp = {"command": "cat notes.md"}
    event = m.hook_event("Bash", inp, result["content"], error, raw)
    assert (event["tool_name"], event["tool_input"]) == ("Bash", inp)
    if error:
        assert (event["hook_event_name"], event["error"]) == ("PostToolUseFailure", result["content"])
    else:
        assert (event["hook_event_name"], event["tool_response"]) == ("PostToolUse", raw)


def test_pinned_missing_names_python_diagnostic():
    event = {"tool_name": "Bash", "hook_event_name": "PostToolUseFailure",
             "error": "Exit code 1\nFileNotFoundError: [Errno 2] No such file or directory: '/w/notes.md'"}
    assert m.missing_names(event) == ["notes.md"]


def test_attachment_association_and_shares(tmp_path):
    first = _hint("explicit", "miss")
    first["attachment"]["content"] = HINT.splitlines()
    records = [*_bash("miss", stderr=DIAG), _hint("implicit"), *_bash("ok"), first, first,
               _hint("orphan", "ok"), _hint("noise", "miss", "unrelated " + HINT),
               *_read("hit", "/srv/backup/notes.md"), *_read("another-miss", error=True)]
    session = m._read_session(_session(tmp_path, "one", records))
    assert session["hints"].count(("miss", HINT)) == 2
    _session(tmp_path, "two", _bash("other"))
    report = _window(tmp_path)["all"]
    assert report["H1_misses_per_session"] == 1
    assert (report["misses_hinted"], report["H2_hinted"]) == (1, 0.5)
    assert (report["hints"], report["H3_used"]) == (2, 1)
    assert report["hints_not_after_a_miss"] == 1


@pytest.mark.parametrize("shown,used,expected", [
    ("~/projects/p/notes.md", "~/projects/p/notes.md", True),
    ("~/projects/p/notes.md", "/home/test/projects/p/notes.md", True),
    ("/srv/backup/notes.md", "/srv/backup/other", True),
    ("/srv/backup/notes.md", "/srv/backup2/other", False),
    ("~/notes.md", "/home/test/other", False),
    ("/notes.md", "/other", False),
])
def test_hint_paths_and_use(monkeypatch, shown, used, expected):
    monkeypatch.setenv("HOME", "/home/test")
    assert m.hint_paths(HINT) == ["~/projects/p/notes.md", "/srv/backup/notes.md"]
    assert m.hint_used([shown], [("r", "Read", {"file_path": used})]) is expected


@pytest.mark.parametrize("position,expected", [(5, 1), (6, 0)])
def test_follow_up_window(tmp_path, position, expected):
    records = [*_bash("miss", stderr=DIAG), _hint("hint", "miss")]
    for i in range(1, position):
        records.extend(_bash(str(i)))
    follow = _bash("find", "find /srv/backup -name notes.md -path /srv/backup/notes.md")
    _session(tmp_path, "first", records + follow)
    _session(tmp_path, "second", [*_bash("miss", stderr=DIAG), _hint("hint2", "miss")])
    _session(tmp_path, "third", follow)
    report = _window(tmp_path)["all"]
    assert report["H3_used"] == expected / 2
    assert report["H4_unsettled"] == expected / 2


def test_zero_denominators(tmp_path):
    report = _window(tmp_path)["all"]
    for key in ("M1_non_use", "H1_misses_per_session", "H2_hinted", "H3_used", "H4_unsettled"):
        assert report[key] is None
