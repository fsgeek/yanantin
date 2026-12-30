"""The steward wake decides from the register alone (2026-12-29): which items are overdue and
whose, and whether today's one wake is already spent. Getting these wrong starts unattended
sessions nobody asked for, or misses the overdue work the unit exists to catch."""

import importlib.util
import json
from datetime import date
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "steward_wake", Path(__file__).parents[2] / "scripts" / "steward_wake.py")
sw = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sw)

REGISTER = """# yanantin's commitments

## Open

| id | commitment | made | due | waiting on | evidence when done |
|----|------------|------|-----|------------|--------------------|
| a | mine and late | 2026-12-01 | 2026-12-20 | steward | x |
| b | mine, later | 2026-12-01 | 2026-12-25 (moved) | steward (with Tony) | x |
| c | timed, now mine | 2026-12-01 | 2026-12-10 | time, then steward | x |
| d | Tony's | 2026-12-01 | 2026-12-05 | tony | x |
| e | another project's | 2026-12-01 | 2026-12-05 | tessera | x |
| f | no date | 2026-12-01 | when Tony has time | steward | x |
| g | not yet due | 2026-12-01 | 2027-01-15 | steward | x |
| h | today | 2026-12-01 | 2026-12-29 | steward | x |

## Closed

| id | commitment | closed | evidence |
|----|------------|--------|----------|
| z | done | 2026-12-01 | 2026-11-01 |
"""


def test_only_the_stewards_past_due_items_oldest_first():
    rows = sw.open_rows(REGISTER)
    assert [r["id"] for r in rows] == list("abcdefgh")  # Closed rows are never read
    assert [r["id"] for r in sw.overdue(rows, date(2026, 12, 29))] == ["c", "a", "b"]


def test_nothing_overdue_on_the_due_date_itself():
    assert sw.overdue(sw.open_rows(REGISTER), date(2026, 12, 9)) == []


def test_one_wake_a_day_counts_only_real_wakes():
    today = date(2026, 12, 29)
    rest = json.dumps({"started": "2026-12-29T16:00:00+00:00", "outcome": "nothing overdue"})
    yesterday = json.dumps({"started": "2026-12-28T16:00:00+00:00", "outcome": "woke"})
    assert not sw.woke_today([rest, yesterday, "not json"], today)
    woke = json.dumps({"started": "2026-12-29T16:00:01+00:00", "outcome": "woke"})
    assert sw.woke_today([rest, woke], today)


def test_the_session_is_never_told_to_push():
    item = {"id": "a", "due_date": "2026-12-20", "waiting": "steward", "commitment": "x"}
    text = sw.prompt(item)
    assert "never push" in text and "docs/requests/" in text and "`a`" in text


def test_session_environment_is_an_allowlist(monkeypatch):
    """Nothing reaches the session by accident: no SSH agent, no API key, no cloud or GitHub
    tokens, and a git ssh command that fails; the login token is the only credential."""
    for k, v in {"SSH_AUTH_SOCK": "/tmp/agent", "ANTHROPIC_API_KEY": "x", "GH_TOKEN": "y",
                 "AWS_SECRET_ACCESS_KEY": "z", "HOME": "/home/t", "LANG": "C.UTF-8"}.items():
        monkeypatch.setenv(k, v)
    env = sw.child_env("token-value")
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == "token-value"
    assert env["GIT_SSH_COMMAND"] == "/bin/false" and env["HOME"] == "/home/t"
    for k in ("SSH_AUTH_SOCK", "ANTHROPIC_API_KEY", "GH_TOKEN", "AWS_SECRET_ACCESS_KEY"):
        assert k not in env


def test_no_bare_bash_and_secrets_denied():
    assert "Bash" not in sw.ALLOWED and all(not a.startswith("Bash(rm") for a in sw.ALLOWED)
    assert not any(a.startswith(("Bash(git push", "Bash(git -C")) for a in sw.ALLOWED)
    assert "Read(~/.config/**)" in sw.DENIED and "Read(~/.ssh/**)" in sw.DENIED
