# SPDX-License-Identifier: Apache-2.0
"""The Scenario jobs no longer install a lock-pin checkout or wrappers (cv#292)."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SCENARIO = (ROOT / ".github" / "workflows" / "scenario.yml").read_text(encoding="utf-8")
DOCUMENT = yaml.safe_load(SCENARIO)


def test_the_scenario_jobs_do_not_checkout_or_sync_the_lock_pin():
    for job in ("scenario-evaluator", "scenario-media"):
        names = [step.get("name", "") for step in DOCUMENT["jobs"][job]["steps"]]
        assert not any("locked pin" in name for name in names)
        text = "\n".join(
            step.get("run", "")
            for step in DOCUMENT["jobs"][job]["steps"]
            if isinstance(step.get("run"), str)
        )
        assert "capability_verifier.evaluator_pin" not in text
        assert "uv sync --locked --directory evaluator" not in text
        assert "run_scenario_media.py" not in text
        assert "run_scenario_evaluator.py" not in text
        assert "imported from" not in text
