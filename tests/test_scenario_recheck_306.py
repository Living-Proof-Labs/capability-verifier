# SPDX-License-Identifier: Apache-2.0
"""Vera's recheck of PR 306 (cv#292 step two).

Passing tests keep the review's Low fixes and the lock-pin docs in place. The
strict xfails are open findings: when one is fixed it turns red, so remove its
marker and keep it as an ordinary test.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from test_scenario_pin_compat import CORNER, LINE, NO_ROOTS, _fake_run, _resolve, _schema_fetch

from capability_verifier.evaluators import Refusal, run_lines

ROOT = Path(__file__).parents[1]

BLOCK = (
    "import importlib.abc, sys\n"
    "class Block(importlib.abc.MetaPathFinder):\n"
    "    def find_spec(self, fullname, path, target=None):\n"
    "        if fullname.split('.')[0] == 'livingproof_evaluator_scenario':\n"
    "            raise ModuleNotFoundError(fullname)\n"
    "        return None\n"
    "sys.meta_path.insert(0, Block())\n"
)


def test_readme_names_grades_not_the_removed_hallway_module():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "capability_verifier.hallway" not in text
    assert "capability_verifier.grades" in text


def test_dockerfile_does_not_mention_the_bundled_scenario_evaluator():
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "evaluator-scenario v1.5.3" not in text


def test_lock_docs_say_a_present_pin_is_always_compared():
    text = " ".join((ROOT / "docs" / "locks.md").read_text(encoding="utf-8").split())
    assert "only if that verifier still requests the package" not in text
    assert "always checks out `releases.verifier` and compares the pin" in text
    assert "the comparison fails closed" in text


def _run_corner(tmp_path: Path, calls: list, phase: str):
    return run_lines(
        LINE + "\n",
        evidence=CORNER,
        out=tmp_path / "out",
        work=tmp_path / "work",
        phase=phase,
        kind="scenario",
        specs_root=ROOT / ".specs-hallway",
        worlds_root=ROOT / ".worlds",
        fetch=lambda url: _schema_fetch(url),
        resolve=_resolve,
        run=_fake_run(calls),
        injected={LINE: NO_ROOTS.read_bytes()},
    )


def test_trial_phase_refusal_names_scenario_1_9_0(tmp_path):
    with pytest.raises(Refusal, match=r">= v1\.9\.0"):
        _run_corner(tmp_path, [], "trial")


@pytest.mark.xfail(
    strict=True,
    reason="PR 306 recheck Medium: with --phase both (the CLI default) a media {world} "
    "lets a v1.6.0 trial run on walk-corner and grade it as walk-hallway",
)
def test_both_phases_refuse_when_only_media_names_the_world(tmp_path):
    calls: list = []
    try:
        _run_corner(tmp_path, calls, "both")
    except Refusal:
        return
    assert not any("-m" in c for c in calls), "the v1.6.0 trial ran on world-graded evidence"


@pytest.mark.xfail(
    strict=True,
    reason="PR 306 recheck High: verify-time grades still import "
    "livingproof_evaluator_scenario.checks (now a dev-group-only package)",
)
def test_a_verify_time_grade_needs_no_scenario_package():
    script = BLOCK + (
        "from pathlib import Path\n"
        "from capability_verifier import grades\n"
        f"result = grades.verify(Path({str(CORNER)!r}))\n"
        "print(result['summary']['grade'])\n"
    )
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONDONTWRITEBYTECODE": "1"}
    done = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, env=env, check=False
    )
    assert done.returncode == 0, done.stderr[-2000:]
