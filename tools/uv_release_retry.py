# SPDX-License-Identifier: Apache-2.0
"""Bound retries of the observed release-wheel transport error; retain uv checks."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path


def run_with_archive_retry(command: list[str], cwd: Path, env: dict) -> None:
    """Retry only the observed GitHub release ZIP transport failure, at most twice.

    Each retry gets a fresh cache, not a dependency/source override. All normal
    resolver, package, TLS and archive checks still run. Other failures stop.
    """
    with tempfile.TemporaryDirectory(prefix="cv-wheel-fetch-") as scratch:
        for attempt in range(3):
            attempt_env = dict(env)
            if attempt:
                attempt_env["UV_CACHE_DIR"] = str(Path(scratch) / str(attempt))
            result = subprocess.run(
                command, cwd=cwd, env=attempt_env, capture_output=True, text=True, check=False
            )
            sys.stdout.write(result.stdout)
            sys.stderr.write(result.stderr)
            if result.returncode == 0:
                return
            observed = (
                "https://github.com/" in result.stderr
                and "/releases/download/" in result.stderr
                and "Encountered an unexpected header" in result.stderr
                and "expected: 0x4034b50" in result.stderr
            )
            if not observed or attempt == 2:
                raise subprocess.CalledProcessError(result.returncode, command)
            print(
                f"Release wheel ZIP fetch failed; retry {attempt + 1}/2 with a fresh cache",
                file=sys.stderr,
            )


if __name__ == "__main__":
    run_with_archive_retry(["uv", *sys.argv[1:]], Path.cwd(), dict(os.environ))
