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


# Codex review, 2026-12-16.

def test_names_with_spaces_and_python_errors():
    assert hook.missing_names(bash("bash: cd: My Project: No such file or directory")) == ["My Project"]
    err = "FileNotFoundError: [Errno 2] No such file or directory: '/tmp/My Notes'"
    assert hook.missing_names(bash(err)) == ["My Notes"]
    assert hook.missing_names(bash('cat: "my file": No such file or directory')) == ["my file"]
    assert hook.missing_names(bash("cat: café: No such file or directory")) == ["café"]


def test_file_contents_are_not_diagnostics():
    read_ok = {"tool_name": "Read", "hook_event_name": "PostToolUse", "tool_input": {"file_path": "/d/guide.md"},
               "tool_response": "1\tcat: config.yaml: No such file or directory\n"}
    assert hook.missing_names(read_ok) == []
    stdout_only = {"tool_name": "Bash", "tool_response": {"stdout": "x: config.yaml: No such file or directory",
                                                           "stderr": ""}}
    assert hook.missing_names(stdout_only) == []


def test_long_output_is_scanned_quickly():
    import time
    t = time.monotonic()
    hook.missing_names(bash("a" * 200_000 + "\n" + "b: " * 50_000))
    assert time.monotonic() - t < 0.1
