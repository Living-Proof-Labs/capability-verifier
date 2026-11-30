# SPDX-License-Identifier: Apache-2.0
import importlib.util
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / ".github/scripts/check_wheel_install.py"
spec = importlib.util.spec_from_file_location("wheel_gate_retry", SCRIPT)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)
BAD_ZIP = (
    "Failed to download https://github.com/example/package/releases/download/v1.0.0/p.whl\n"
    "Encountered an unexpected header (actual: 0x783f3c0a, expected: 0x4034b50)."
)


@pytest.mark.parametrize("errors", [[BAD_ZIP, ""], [BAD_ZIP, BAD_ZIP, ""]])
def test_archive_fetch_retries_with_fresh_cache_without_changing_install(
    errors, tmp_path, monkeypatch
):
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        error = errors[len(calls) - 1]
        return subprocess.CompletedProcess(command, bool(error), "", error)

    monkeypatch.setattr(gate.subprocess, "run", run)
    command = ["uv", "pip", "install", "--python", "venv/python", "candidate.whl"]
    gate.install_with_archive_retry(command, tmp_path, {"UV_CACHE_DIR": "original"})
    assert len(calls) == len(errors)
    assert all(c[0] == command and c[1]["cwd"] == tmp_path for c in calls)
    caches = [c[1]["env"]["UV_CACHE_DIR"] for c in calls]
    assert len(set(caches)) == len(caches)
    assert caches[0] == "original"


@pytest.mark.parametrize(
    "error,count",
    [
        (BAD_ZIP, 3),
        ("checksum mismatch", 1),
        ("TLS certificate failed", 1),
        ("dependency conflict", 1),
        ("permission denied", 1),
        (BAD_ZIP.replace("https://github.com/", "https://other.invalid/"), 1),
    ],
)
def test_terminal_and_unrelated_failures_stay_failures(error, count, tmp_path, monkeypatch):
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 1, "", error)

    monkeypatch.setattr(gate.subprocess, "run", run)
    with pytest.raises(subprocess.CalledProcessError):
        gate.install_with_archive_retry(["uv", "pip", "install", "candidate.whl"], tmp_path, {})
    assert len(calls) == count
