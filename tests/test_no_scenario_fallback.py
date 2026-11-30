# SPDX-License-Identifier: Apache-2.0
"""No undeclared wrappers, evaluator pins or synthesized grading cards (#292)."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from capability_verifier.collect import main

ROOT = Path(__file__).parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
SCENARIO = yaml.safe_load((WORKFLOWS / "scenario.yml").read_text(encoding="utf-8"))
WALK = yaml.safe_load((WORKFLOWS / "walk-hallway.yml").read_text(encoding="utf-8"))


def test_workflows_have_no_undeclared_scenario_card_fallback():
    for workflow in (SCENARIO, WALK):
        text = json.dumps(workflow)
        assert "livingproof-evaluator-scenario" not in text
        assert "mode=wrapper" not in text
    jobs = SCENARIO["jobs"]
    assert "scenario-evaluator" not in jobs
    assert "scenario-media" not in jobs
    assert "evidence" in jobs["verify"]["needs"]
    assert "if" not in jobs["verify"]
    assert jobs["report"]["if"] == "${{ !cancelled() && needs.verify.result == 'success' }}"
    definition = (ROOT / "src/capability_verifier/definition.py").read_text()
    assert "livingproof-evaluator-scenario" not in definition


def test_collecting_files_does_not_invent_a_scenario_card(tmp_path):
    """A skip note, or no scenario results at all, leaves the bundle without a Scenario card."""
    bundle = {
        "results": [{"id": "trial-01", "assessments": [{"evaluator": "hallway-exit-reached"}]}],
        "assessment": {"runs": [{"grade": "FAIL", "conclusion": "FAIL"}]},
    }
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(bundle) + "\n", encoding="utf-8")
    directory = tmp_path / "downloads"
    skipped = directory / "evaluator-results-livingproof-scenario-stock"
    skipped.mkdir(parents=True)
    (skipped / "NO-SCENARIO-RESULTS.txt").write_text(
        "no scenario evaluator declared\n", encoding="utf-8"
    )
    report = tmp_path / "reports"
    report.mkdir()
    assert main([str(manifest), str(directory), str(report)]) == 0
    stored = json.loads(manifest.read_text(encoding="utf-8"))
    assert stored["results"][0].get("evaluator_results") in (None, [])
    assert stored["assessment"]["runs"][0]["conclusion"] == "FAIL"
    assert "scenario_provenance" not in stored["assessment"]
