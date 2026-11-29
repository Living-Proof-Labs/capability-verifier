# SPDX-License-Identifier: Apache-2.0
"""scenario-media runs the declared loader, not a hardcoded wrapper (cv#292)."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SCENARIO = yaml.safe_load((ROOT / ".github" / "workflows" / "scenario.yml").read_text())


def _script(job: str, name: str) -> str:
    step = next(
        item for item in SCENARIO["jobs"][job]["steps"] if item.get("name", "").startswith(name)
    )
    return step["run"]


def test_the_wrappers_are_gone():
    assert not (ROOT / "tools" / "run_scenario_media.py").is_file()
    assert not (ROOT / "tools" / "run_scenario_evaluator.py").is_file()


def test_the_media_job_runs_the_declared_loader():
    script = _script("scenario-media", "Scenario evaluator on the recordings")
    assert "capability_verifier.evaluators run" in script
    assert "--phase media" in script
    assert "--specs-root .specs-hallway" in script
    assert "--worlds-root .worlds" in script
    assert "run_scenario_media.py" not in script
    assert "expected declared or skip" in script
    assert 'mode" = wrapper' not in script


def test_the_trial_job_runs_the_declared_loader():
    script = _script("scenario-evaluator", "Scenario evaluator, one result file per trial")
    assert "capability_verifier.evaluators run" in script
    assert "--phase trial" in script
    assert "--worlds-root .worlds" in script
    assert "run_scenario_evaluator.py" not in script
