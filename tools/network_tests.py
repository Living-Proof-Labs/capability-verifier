# SPDX-License-Identifier: Apache-2.0
"""Run every LIVINGPROOF_NETWORK test with the network on; a skip or an empty run fails (#303).

The network tests skip unless LIVINGPROOF_NETWORK=1, so the ordinary test run skips them.
This finds every test file that mentions the switch, so a new network test is picked up
without a workflow change, runs those files with the switch set, and then reads the JUnit
report: any skipped case, or no case at all, fails the run.
"""

from __future__ import annotations

import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

SWITCH = "LIVINGPROOF_NETWORK"
REPORT = Path("artifacts/network-tests.xml")


def network_test_files(root: Path) -> list[Path]:
    return sorted(
        path
        for path in (root / "tests").rglob("*.py")
        if SWITCH in path.read_text(encoding="utf-8")
    )


def environment(base: dict[str, str]) -> dict[str, str]:
    return {**base, SWITCH: "1"}


def _cases(junit: str):
    return ET.fromstring(junit).iter("testcase")


def ran_cases(junit: str) -> int:
    return sum(1 for _ in _cases(junit))


def skipped_cases(junit: str) -> list[str]:
    return [
        f"{case.get('classname')}::{case.get('name')}"
        for case in _cases(junit)
        if case.find("skipped") is not None
    ]


def problems(junit: str) -> list[str]:
    found = []
    if ran_cases(junit) == 0:
        found.append("no network tests ran")
    found += [f"skipped with the network on: {case}" for case in skipped_cases(junit)]
    return found


def main() -> int:
    root = Path.cwd()
    files = [path.relative_to(root).as_posix() for path in network_test_files(root)]
    print("Network test files:", *files, sep="\n  ", flush=True)
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, "-m", "pytest", "-v", "-rs", f"--junitxml={REPORT}", *files]
    result = subprocess.run(command, env=environment(dict(os.environ)), check=False)
    found = problems(REPORT.read_text(encoding="utf-8"))
    for problem in found:
        print(f"ERROR: {problem}", file=sys.stderr)
    return result.returncode or (1 if found else 0)


if __name__ == "__main__":
    raise SystemExit(main())
