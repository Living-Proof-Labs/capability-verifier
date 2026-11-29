# SPDX-License-Identifier: Apache-2.0
"""An empty or Scenario-less evaluators input does not write a Scenario card (#292).

Putting the undeclared wrapper default back, or routing a declaration without a
Scenario line to wrapper, fails this test. World-graded declarations still use
the wrappers. The lock pin stays: the wrapper path needs it.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import yaml

from capability_verifier.collect import main

ROOT = Path(__file__).parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
SCENARIO = yaml.safe_load((WORKFLOWS / "scenario.yml").read_text(encoding="utf-8"))
WALK = yaml.safe_load((WORKFLOWS / "walk-hallway.yml").read_text(encoding="utf-8"))


def _script(job: str, name: str) -> str:
    step = next(
        item for item in SCENARIO["jobs"][job]["steps"] if item.get("name", "").startswith(name)
    )
    return step["run"]


def test_workflows_have_no_undeclared_scenario_card_fallback():
    """The default is skip, not wrapper, and empty evaluators writes no Scenario card."""
    trial = _script("scenario-evaluator", "Scenario evaluator, one result file per trial")
    media = _script("scenario-media", "Scenario evaluator on the recordings")
    for script in (trial, media):
        assert re.search(r"^mode=skip$", script, re.MULTILINE), script
        assert not re.search(r"^mode=wrapper$", script, re.MULTILINE), script
        assert 'if [ -n "$EVALUATORS" ]' in script
        assert "expected declared, wrapper, or skip" in script

    descriptions = [
        SCENARIO[True]["workflow_call"]["inputs"]["evaluators"]["description"],
        WALK[True]["workflow_call"]["inputs"]["evaluators"]["description"],
        (ROOT / "README.md").read_text(encoding="utf-8"),
        (ROOT / "docs" / "locks.md").read_text(encoding="utf-8"),
        (WORKFLOWS / "scenario.yml").read_text(encoding="utf-8").split("jobs:")[0],
    ]
    for text in descriptions:
        assert "no Scenario card" in text, text[:200]
        assert "no Run Integrity card" in text

    for job in ("scenario-evaluator", "scenario-media"):
        condition = " ".join(str(SCENARIO["jobs"][job]["if"]).split())
        assert "inputs.evaluators != ''" in condition
        assert "evaluator-commit != ''" not in condition

    report_if = " ".join(str(SCENARIO["jobs"]["report"]["if"]).split())
    assert "scenario-evaluator.result == 'success'" in report_if
    assert "scenario-evaluator.result == 'skipped'" in report_if
    assert "inputs.evaluators == ''" in report_if
    assert "scenario-media" not in SCENARIO["jobs"]["report"]["if"]

    # The lock pin stays: world-graded wrappers still install that checkout.
    locks = (ROOT / "docs" / "locks.md").read_text(encoding="utf-8")
    assert "evaluators.livingproof-evaluator-scenario.commit" in locks
    definition = (ROOT / "src" / "capability_verifier" / "definition.py").read_text(
        encoding="utf-8"
    )
    assert '"evaluators": ("livingproof-evaluator-scenario",)' in definition


def _report_would_run(
    condition: str,
    *,
    verify: str,
    scenario_evaluator: str,
    evaluators: str,
    cancelled: bool = False,
) -> bool:
    values = {
        "!cancelled()": "false" if cancelled else "true",
        "needs.verify.result == 'success'": "true" if verify == "success" else "false",
        "needs.scenario-evaluator.result == 'success'": (
            "true" if scenario_evaluator == "success" else "false"
        ),
        "needs.scenario-evaluator.result == 'skipped'": (
            "true" if scenario_evaluator == "skipped" else "false"
        ),
        "inputs.evaluators == ''": "true" if evaluators == "" else "false",
    }
    expr = condition.replace("${{", "").replace("}}", "").strip()
    for token, value in sorted(values.items(), key=lambda item: -len(item[0])):
        expr = expr.replace(token, value)
    expr = expr.replace("&&", " and ").replace("||", " or ")
    leftover = re.findall(r"[A-Za-z_][\w.]*", expr)
    leftover = [word for word in leftover if word not in {"true", "false", "and", "or"}]
    assert not leftover, f"unsubstituted report if: {condition!r} -> {leftover}"
    tree = ast.parse(expr, mode="eval")
    return bool(
        eval(
            compile(tree, "<report-if>", "eval"),
            {"__builtins__": {}},
            {"true": True, "false": False},
        )
    )


def test_the_report_runs_when_scenario_jobs_are_skipped_because_nothing_was_declared():
    """An empty evaluators input skips scenario-evaluator; the report must still run."""
    condition = SCENARIO["jobs"]["report"]["if"]
    assert _report_would_run(
        condition, verify="success", scenario_evaluator="skipped", evaluators=""
    )
    declared = "owner/repo@v1.0.0/e.json"
    assert _report_would_run(
        condition, verify="success", scenario_evaluator="success", evaluators=declared
    )
    assert not _report_would_run(
        condition, verify="success", scenario_evaluator="skipped", evaluators=declared
    )
    assert not _report_would_run(
        condition, verify="success", scenario_evaluator="failure", evaluators=""
    )
    assert not _report_would_run(
        condition, verify="failure", scenario_evaluator="skipped", evaluators=""
    )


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
