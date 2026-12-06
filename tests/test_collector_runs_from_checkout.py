# SPDX-License-Identifier: Apache-2.0
"""Collection belongs to the installed verifier's bundle writer, before rendering."""

import ast
import hashlib
import json
import re
from pathlib import Path

import pytest
import yaml

from capability_verifier import collect
from capability_verifier.run import write_bundle

ROOT = Path(__file__).parents[1]
WORKFLOW = (ROOT / ".github/workflows/scenario.yml").read_text()
COLLECT_PATH = ROOT / "src/capability_verifier/collect.py"
JOBS = yaml.safe_load(WORKFLOW)["jobs"]


def test_verification_uses_installed_wheel_and_collects_before_report():
    steps = JOBS["verify"]["steps"]
    checkout = next(s for s in steps if str(s.get("uses", "")).startswith("actions/checkout@"))
    assert checkout["with"] == {
        "repository": "${{ job.workflow_repository }}",
        "ref": "${{ job.workflow_sha }}",
        "path": "trial-workflow",
        "persist-credentials": False,
    }
    execute = next(s for s in steps if s.get("name") == "Run only declared evaluators")
    assert steps.index(checkout) < steps.index(execute)
    assert "/opt/livingproof/bin/python -I -m capability_verifier.run" in execute["run"]
    assert "--report-bundle --evaluators evaluators.txt" in execute["run"]
    assert "verify" in JOBS["report"]["needs"]
    assert "needs.verify.result == 'success'" in JOBS["report"]["if"]
    assert all("collect.py" not in s.get("run", "") for s in JOBS["report"]["steps"])


def test_the_workflow_carries_no_copy_of_the_collector():
    assert "COLLECT" not in WORKFLOW  # the heredoc delimiter
    assert "/tmp/collect_evaluator_results.py" not in WORKFLOW
    tree = ast.parse(COLLECT_PATH.read_text(encoding="utf-8"))
    names = [node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]
    assert names, "collect.py defines no function; this check would pass for any workflow"
    pasted = [
        name for name in names if re.search(rf"^\s*def {re.escape(name)}\(", WORKFLOW, re.MULTILINE)
    ]
    assert pasted == []
    # No run of six non-blank collector lines may appear in the workflow either.
    lines = [line.strip() for line in COLLECT_PATH.read_text(encoding="utf-8").splitlines()]
    lines = [line for line in lines if len(line) > 12]
    workflow = [line.strip() for line in WORKFLOW.splitlines()]
    for start in range(len(lines) - 5):
        window = lines[start : start + 6]
        assert not any(workflow[i : i + 6] == window for i in range(len(workflow) - 5)), window


def _bundle_inputs(tmp_path, monkeypatch):
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    observation = evidence / "trial.json"
    observation.write_text('{"observed": true}\n')
    sha = hashlib.sha256(observation.read_bytes()).hexdigest()
    manifest = {
        "run_id": "current-run",
        "configuration": {"name": "stock", "version": "1.0.0"},
        "robot": {"id": "test-robot"},
        "world": {"id": "test-world", "version": "1.0.0"},
        "plan": {},
        "lock": {
            "content": {
                "scenario": "test-capability@1.0.0",
                "releases": {
                    "specs": {"repository": "Example/specs", "tag": "v1.0.0", "commit": "a" * 40}
                },
            }
        },
        "trials": {"results": [{"index": 1, "path": "trial.json", "sha256": sha}]},
    }
    output = tmp_path / "verified"
    result = {"decisions": [], "input_sha256": "b" * 64}
    monkeypatch.setenv("SOURCE_COMMIT", "c" * 40)
    monkeypatch.setenv("LIVINGPROOF_VERIFIER_VERSION", "1.0.0")
    return manifest, evidence / "manifest.json", output, result


def test_bundle_writer_invokes_current_collector_before_manifest_publication(tmp_path, monkeypatch):
    args = _bundle_inputs(tmp_path, monkeypatch)
    observed = []

    def marker(bundle, directory, report_dir):
        assert directory == args[2] / "evaluators"
        assert report_dir == args[2] / "reports"
        assert not (args[2] / "bundle/manifest.json").exists()
        observed.append(True)
        bundle["collection_marker"] = "current collector"

    monkeypatch.setattr(collect, "collect", marker)
    write_bundle(*args)
    assert observed == [True]
    stored = json.loads((args[2] / "bundle/manifest.json").read_text())
    assert stored["collection_marker"] == "current collector"


def test_bundle_writer_collects_actual_trial_result_without_assigning_a_grade(
    tmp_path, monkeypatch
):
    args = _bundle_inputs(tmp_path, monkeypatch)
    results = args[2] / "evaluators/example-observer"
    results.mkdir(parents=True)
    document = {
        "format": "livingproof-evaluator-result/1.1.0",
        "evaluator": {"id": "example-observer", "version": "1.0.0"},
        "inputs": [],
        "scenario": {"trial_id": "stock-seed-01", "steps": []},
    }
    (results / "trial.json").write_text(json.dumps(document))
    write_bundle(*args)
    stored = json.loads((args[2] / "bundle/manifest.json").read_text())
    assert stored["results"][0]["evaluator_results"] == [document]
    assert "decision" not in stored["results"][0]
    assert "grade" not in stored["assessment"]["runs"][0]


def test_collection_failure_prevents_bundle_manifest_publication(tmp_path, monkeypatch):
    args = _bundle_inputs(tmp_path, monkeypatch)

    def refuse(*args, **kwargs):
        raise collect.ThresholdCitationError("threshold digest mismatch")

    monkeypatch.setattr(collect, "collect", refuse)
    with pytest.raises(collect.ThresholdCitationError, match="threshold digest mismatch"):
        write_bundle(*args)
    assert not (args[2] / "bundle/manifest.json").exists()
