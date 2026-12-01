# SPDX-License-Identifier: Apache-2.0
"""Stable required job IDs execute the generic installed grading contract."""

import json
from pathlib import Path

import yaml

ROOT = Path(__file__).parents[1]


def jobs():
    return yaml.safe_load((ROOT / ".github/workflows/verify.yml").read_text())["jobs"]


def test_declared_fixture_uses_current_source_without_simulation():
    job = jobs()["scenario-e2e"]
    assert "uses" not in job
    assert job["permissions"] == {"contents": "read"}
    assert any(s.get("run") == "task consumer:smoke" for s in job["steps"])
    checkout = job["steps"][0]["with"]
    assert checkout["ref"] == "${{ github.event.pull_request.head.sha || github.sha }}"
    assert checkout["persist-credentials"] is False
    runtime = yaml.safe_load((ROOT / "Taskfile.runtime.yml").read_text())
    commands = runtime["tasks"]["consumer:smoke"]["cmds"]
    assert any("tools/consumer_smoke.py" in c and "--reporter" in c for c in commands)
    assert any(
        "test_declared_pipeline.py" in c and "--junitxml=artifacts/consumer.xml" in c
        for c in commands
    )
    assert not any("simulate" in c or "scenario.yml" in c for c in commands)


def test_same_run_artifact_and_individual_tests_are_required():
    j = jobs()
    upload = next(s for s in j["scenario-e2e"]["steps"] if "upload-artifact" in s.get("uses", ""))[
        "with"
    ]
    check = j["scenario-e2e-check"]
    download = next(s for s in check["steps"] if "download-artifact" in s.get("uses", ""))["with"]
    assert (
        upload["name"]
        == download["name"]
        == "declared-e2e-${{ github.run_id }}-${{ github.run_attempt }}"
    )
    assert "artifacts/consumer.xml" in upload["path"]
    assert upload["if-no-files-found"] == "error"
    step = check["steps"][-1]
    assert step["env"]["EXECUTION_RESULT"] == "${{ needs.scenario-e2e.result }}"
    assert 'test "$EXECUTION_RESULT" = success' in step["run"]
    assert "tools/test_results.py" in step["run"] and "--publish-check false" in step["run"]


def test_required_gate_and_release_cannot_skip_declared_contract():
    j = jobs()
    required = {"scenario-e2e-plan", "scenario-e2e", "scenario-e2e-check", "wheel-install"}
    gate = j["verification-gate"]
    assert required <= set(gate["needs"])
    assert not any(required & set(v) for v in json.loads(gate["env"]["ALLOWED_SKIPS"]).values())
    assert "scenario-e2e-check" in j["release"]["needs"]
