import importlib.util
import sys
from pathlib import Path

import pytest


@pytest.fixture(scope="module")
def failed_hosts():
    script = Path(__file__).resolve().parents[2] / "scripts" / "refresh_machines.py"
    spec = importlib.util.spec_from_file_location("refresh_machines", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setitem(sys.modules, spec.name, module)
        spec.loader.exec_module(module)
        yield module.failed_hosts


@pytest.mark.parametrize(
    "result",
    [
        pytest.param({"failed": "walk"}, id="walk-failed"),
        pytest.param({"failed": "copy", "exit": 0}, id="copy-failed-with-zero-exit"),
        pytest.param({"failed": "landing", "landing": False}, id="landing-failed"),
        pytest.param({"failed": ""}, id="failure-marker-without-detail"),
        pytest.param(
            {"failed": "copy", "exit": 1, "landing": True},
            id="explicit-failure-with-completed-landing",
        ),
        pytest.param({"exit": 1}, id="nonzero-exit-without-landing"),
        pytest.param({"exit": -15}, id="signal-exit-without-landing"),
        pytest.param({"exit": 1, "landing": False}, id="nonzero-exit-with-incomplete-landing"),
        pytest.param({"skipped": "no machine-id"}, id="unreachable-host-without-exit"),
        pytest.param({"skipped": "invalid machine-id", "exit": 0}, id="unusable-machine-id"),
        pytest.param({"skipped": "SSH timed out"}, id="other-skip-reason"),
        pytest.param({"skipped": ""}, id="skip-without-detail"),
        pytest.param({"skipped": None}, id="skip-with-null-detail"),
        pytest.param({"skipped": "same machine as"}, id="duplicate-skip-without-peer"),
        pytest.param(
            {"skipped": "cannot verify same machine as primary"},
            id="duplicate-phrase-inside-other-reason",
        ),
        pytest.param(
            {"skipped": "same machine as primary", "exit": 1},
            id="duplicate-marker-with-nonzero-exit",
        ),
    ],
)
def test_failure_result_is_returned(failed_hosts, result):
    assert failed_hosts([result]) == [result]


@pytest.mark.parametrize(
    "result",
    [
        pytest.param({"exit": 0}, id="zero-exit-without-landing"),
        pytest.param({"exit": 0, "landing": True}, id="completed-landing"),
        pytest.param({"exit": 1, "landing": True}, id="completed-landing-with-failed-speed-gate"),
        pytest.param({"skipped": "same machine as primary"}, id="duplicate-machine"),
    ],
)
def test_success_result_is_excluded(failed_hosts, result):
    assert failed_hosts([result]) == []


def test_only_failed_machines_are_returned_from_mixed_night(failed_hosts):
    skipped = {"host": "wam-desktop", "skipped": "no machine-id"}
    failed = {"host": "worker", "failed": "walk", "exit": 255}
    results = [
        {"host": "primary", "exit": 0, "landing": True},
        skipped,
        {"host": "alias", "skipped": "same machine as primary"},
        failed,
        {"host": "slow", "exit": 1, "landing": True},
    ]

    assert failed_hosts(results) == [skipped, failed]


def test_no_results_means_no_failed_hosts(failed_hosts):
    assert failed_hosts([]) == []
