# SPDX-License-Identifier: Apache-2.0
"""The media job no longer fetches a lock-pin tag or runs the wrapper (cv#292)."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SCENARIO = yaml.safe_load((ROOT / ".github" / "workflows" / "scenario.yml").read_text())


def test_the_media_step_does_not_fetch_a_lock_pin_tag():
    step = next(
        item
        for item in SCENARIO["jobs"]["scenario-media"]["steps"]
        if item.get("name", "").startswith("Scenario evaluator on the recordings")
    )
    script = step["run"]
    assert "capability_verifier.evaluator_pin" not in script
    assert "run_scenario_media.py" not in script
    assert "--worlds-root .worlds" in script
