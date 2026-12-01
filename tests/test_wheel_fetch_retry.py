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
    gate.run_with_archive_retry(command, tmp_path, {"UV_CACHE_DIR": "original"})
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
        gate.run_with_archive_retry(["uv", "pip", "install", "candidate.whl"], tmp_path, {})
    assert len(calls) == count


def test_locked_setup_and_clean_install_share_the_retry_boundary():
    root = Path(__file__).parents[1]
    taskfile = (root / "Taskfile.runtime.yml").read_text()
    assert "python tools/uv_release_retry.py sync --locked --no-python-downloads" in taskfile
    assert "from uv_release_retry import run_with_archive_retry" in SCRIPT.read_text()


@pytest.mark.parametrize(
    "arguments",
    [
        ["sync", "--locked", "--no-python-downloads"],
        [
            "pip",
            "install",
            "--no-cache",
            "-q",
            "livingproof@git+https://github.com/Living-Proof-Labs/livingproof@v1.4.9",
            ".",
        ],
    ],
)
def test_wrapper_preserves_arguments_across_retry(tmp_path, arguments):
    import os

    executable = tmp_path / "uv"
    counter = tmp_path / "calls"
    executable.write_text(
        "#!/bin/sh\n"
        'printf "%s\\n" "$*" >> "$CALLS"\n'
        'if [ "$(wc -l < "$CALLS")" = 1 ]; then\n'
        f"  printf '%s\\n' '{BAD_ZIP}' >&2; exit 1\n"
        "fi\n"
    )
    executable.chmod(0o755)
    result = subprocess.run(
        [
            "python",
            str(Path(__file__).parents[1] / "tools/uv_release_retry.py"),
            *arguments,
        ],
        env={
            **os.environ,
            "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
            "CALLS": str(counter),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert counter.read_text().splitlines() == [" ".join(arguments)] * 2


def test_executor_install_uses_same_bounded_retry_without_changing_pins():
    dockerfile = (Path(__file__).parents[1] / "Dockerfile").read_text()
    assert "COPY tools/uv_release_retry.py /tmp/cv/uv_release_retry.py" in dockerfile
    assert (
        "VIRTUAL_ENV=/opt/lpl python3 uv_release_retry.py pip install --no-cache -q" in dockerfile
    )
    assert (
        '"livingproof @ git+https://github.com/Living-Proof-Labs/livingproof@${LIVINGPROOF_REF}" .'
        in dockerfile
    )
    assert "ARG LIVINGPROOF_REF=v1.4.9" in dockerfile
    assert "rm -rf /tmp/cv" in dockerfile
