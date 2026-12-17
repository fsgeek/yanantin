"""The where-on-miss hook names the paths a tool reported missing (2026-12-16)."""

import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "where_on_miss", Path(__file__).parents[2] / "scripts/hooks/where-on-miss.py")
hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook)


def bash(stderr: str) -> dict:
    return {"tool_name": "Bash", "tool_input": {"command": "x"}, "tool_response": {"stdout": "", "stderr": stderr}}


def test_common_shell_messages_name_the_last_component():
    msgs = ("ls: cannot access '/home/t/projects/fsgeek-ca': No such file or directory\n"
            "cd: projects/tupay-private/: No such file or directory\n"
            "grep: fsgeek-ca: No such file or directory")
    assert hook.missing_names(bash(msgs)) == ["fsgeek-ca", "tupay-private"]  # repeat dropped, capped at 2


def test_quiet_when_nothing_is_missing_or_the_name_is_too_short():
    assert hook.missing_names(bash("all fine")) == []
    assert hook.missing_names(bash("cat: ..: No such file or directory\ncat: a: No such file or directory")) == []


def test_a_failed_tool_call_reports_through_error():
    event = {"tool_name": "Bash", "error": "Exit code 2\nls: cannot access 'notes-2025': No such file or directory"}
    assert hook.missing_names(event) == ["notes-2025"]


def test_read_of_a_missing_file_uses_its_path():
    event = {"tool_name": "Read", "tool_input": {"file_path": "/home/t/projects/x/epistemic-congestion.md"},
             "tool_response": "File does not exist."}
    assert hook.missing_names(event) == ["epistemic-congestion.md"]
