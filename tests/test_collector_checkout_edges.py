# SPDX-License-Identifier: Apache-2.0
"""What the report job's checkout needs for ``collect.py`` to run there (PR 289 edges).

The report job runs ``python3 workflow-src/src/capability_verifier/collect.py`` in the
reporter container. That is a script run: its own directory is ``sys.path[0]``, the package is
not installed, and only the standard library is there. These tests pin what makes that work, and
close the gaps a hand check found in the copy guard: a pasted chunk with a short line in it, or
fewer than six lines, was not seen.
"""

from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).parents[1]
WORKFLOW = (ROOT / ".github/workflows/scenario.yml").read_text(encoding="utf-8")
COLLECT = ROOT / "src/capability_verifier/collect.py"
JOBS = yaml.safe_load(WORKFLOW)["jobs"]
REPORT = JOBS["report"]["steps"]


def test_collect_py_imports_only_the_standard_library():
    """The report container has no capability_verifier package, so a sibling import fails there."""
    tree = ast.parse(COLLECT.read_text(encoding="utf-8"))
    modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "a relative import cannot run as a script"
            modules.add((node.module or "").split(".")[0])
    assert modules
    assert sorted(modules - set(sys.stdlib_module_names)) == []


def test_no_module_beside_collect_py_shadows_a_standard_library_module():
    """Running the file puts its directory first on sys.path, ahead of the standard library."""
    beside = {path.stem for path in COLLECT.parent.glob("*.py")}
    beside |= {path.name for path in COLLECT.parent.iterdir() if path.is_dir()}
    assert sorted(beside & set(sys.stdlib_module_names)) == []


def test_collect_py_runs_as_a_bare_script_without_the_package_or_site_packages(tmp_path):
    """The reporter image runs it with nothing installed. ``-S`` leaves out site-packages."""
    reports = tmp_path / "reports"
    reports.mkdir()
    env = {"PATH": os.environ.get("PATH", ""), "HOME": str(tmp_path)}
    done = subprocess.run(
        [sys.executable, "-S", str(COLLECT), "--place-integrity", str(reports)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    usage = subprocess.run(
        [sys.executable, "-S", str(COLLECT)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert usage.returncode == 2
    assert "usage: collect.py BUNDLE_MANIFEST RESULTS_DIR REPORT_DIR" in usage.stderr


def _significant(text: str) -> list[str]:
    lines = [line.strip() for line in text.splitlines()]
    return [line for line in lines if len(line) > 12 and not line.startswith("#")]


def test_no_four_collector_lines_in_a_row_appear_in_the_workflow():
    """The copy guard counts consecutive lines. Short and blank lines break that count, so a
    pasted chunk with a closing bracket in it was not seen. Here both sides drop them first."""
    collector = _significant(COLLECT.read_text(encoding="utf-8"))
    workflow = _significant(WORKFLOW)
    assert len(collector) > 500
    seen = {tuple(workflow[i : i + 4]) for i in range(len(workflow) - 3)}
    pasted = [
        collector[i : i + 4]
        for i in range(len(collector) - 3)
        if tuple(collector[i : i + 4]) in seen
    ]
    assert pasted == []


def test_the_checkout_is_pinned_like_every_other_checkout_in_the_workflow():
    pins = {
        step["uses"]
        for job in JOBS.values()
        for step in job.get("steps", [])
        if str(step.get("uses", "")).startswith("actions/checkout@")
    }
    assert len(pins) == 1, f"one pinned checkout action across the workflow, got {sorted(pins)}"
    assert re.fullmatch(r"actions/checkout@[0-9a-f]{40}", next(iter(pins)))


def test_the_checkout_path_is_not_a_directory_the_report_job_uses():
    """workflow-src must not collide with the downloaded bundle, the results or the reports."""
    (checkout,) = [s for s in REPORT if str(s.get("uses", "")).startswith("actions/checkout@")]
    path = checkout["with"]["path"]
    used = {
        str(step["with"]["path"])
        for step in REPORT
        if str(step.get("uses", "")).startswith("actions/download-artifact@")
    } | {"reports", "verified", "evaluator-results", "links"}
    assert path not in used
    assert all(
        not path.startswith(f"{other}/") and not other.startswith(f"{path}/") for other in used
    )
    assert not Path(path).is_absolute() and ".." not in Path(path).parts
