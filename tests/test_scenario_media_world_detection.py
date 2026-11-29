# SPDX-License-Identifier: Apache-2.0
"""The wrapper media step no longer decides world documents from a lock pin (#292).

A Scenario declaration starts the media job. A lock pin alone does not.
World-file readiness for older descriptors lives in the declared loader.
"""

from __future__ import annotations

from pathlib import Path

from test_scenario_loader import _run_step, _script

WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "scenario.yml"


def test_wrapper_mode_does_not_write_a_no_media_note(tmp_path):
    script = _script("scenario-media", "Scenario evaluator on the recordings")
    done, log = _run_step(
        script,
        "wrapper",
        tmp_path / "media",
        evaluator_commit="",
        manifest='{"plan": {"scenario": "walk-hallway@0.1.0"}}\n',
    )
    text = (done.stderr or "") + (done.stdout or "")
    assert done.returncode != 0, text or log
    assert "expected declared or skip" in text
    assert not list((tmp_path / "media" / "evaluator-results").rglob("NO-MEDIA-RESULTS.txt"))


def test_scenario_workflow_does_not_key_media_off_the_lock_pin():
    text = WORKFLOW.read_text()
    assert "NO-MEDIA-RESULTS.txt" not in text
    assert "uses_world" not in text
