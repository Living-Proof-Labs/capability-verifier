# SPDX-License-Identifier: Apache-2.0
"""Verify runs scenario.yml end to end at the PR head before a release (#307).

Tests parsed scenario.yml and ran single steps with stubs, so the first real run of its
Scenario jobs was a consumer's run after a release. The Verify workflow now calls
``./.github/workflows/scenario.yml`` (this commit's copy) on a walk-hallway run, a
walk-corner run and an unsupported robot, each with a declared Scenario line, and the
``scenario-e2e-check`` job fails on a failed Scenario job or on any card that differs
from ``.github/scenario-e2e/expected.json``.
"""

import importlib.util
import json
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[1]
VERIFY = ROOT / ".github/workflows/verify.yml"
CHECKER = ROOT / ".github/scripts/check_scenario_e2e.py"
E2E = ROOT / ".github/scenario-e2e"
EXPECTED = E2E / "expected.json"
SCENARIO_LINE = re.compile(
    r"^Living-Proof-Labs/livingproof-evaluator-scenario@v\d+\.\d+\.\d+/livingproof-evaluator\.json$"
)


def _jobs():
    return yaml.safe_load(VERIFY.read_text(encoding="utf-8"))["jobs"]


def _cases():
    return json.loads((E2E / "cases.json").read_text(encoding="utf-8"))["cases"]


def _checker():
    spec = importlib.util.spec_from_file_location("check_scenario_e2e", CHECKER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_verify_calls_this_commits_scenario_workflow():
    jobs = _jobs()
    job = jobs["scenario-e2e"]
    assert job["uses"] == "./.github/workflows/scenario.yml"
    assert job["needs"] == "scenario-e2e-plan"
    assert job["strategy"]["matrix"]["include"] == (
        "${{ fromJSON(needs.scenario-e2e-plan.outputs.cases) }}"
    )
    assert job["with"]["evaluators"] == "${{ needs.scenario-e2e-plan.outputs.evaluators }}"
    run = jobs["scenario-e2e-plan"]["steps"][-1]["run"]
    assert "check_scenario_e2e.py --plan .github/scenario-e2e" in run
    assert job["strategy"]["fail-fast"] is False
    assert job["permissions"] == {"contents": "read", "pull-requests": "write"}
    w = job["with"]
    assert w["check"] is False
    assert w["comment"] is False
    assert w["media"] is True
    for key in ("repository", "ref", "configurations", "verification-lock", "artifact-prefix"):
        assert w[key] == "${{ matrix." + key.replace("-", "_") + " }}", key


def test_every_case_declares_a_scenario_line(monkeypatch):
    monkeypatch.chdir(ROOT)
    output = _checker().plan(E2E, ROOT)
    cases = output.splitlines()[0]
    assert cases.startswith("cases=")
    assert json.loads(cases.removeprefix("cases=")) == _cases()
    body = output.split("evaluators<<", 1)[1].splitlines()
    delimiter, lines = body[0], body[1:-1]
    assert body[-1] == delimiter
    assert any(SCENARIO_LINE.match(line) for line in lines), lines


def test_cases_cover_walk_hallway_walk_corner_and_an_unsupported_robot():
    cases = _cases()
    ids = [case["id"] for case in cases]
    assert len(ids) == len(set(ids))
    scenarios = {}
    for case in cases:
        lock = json.loads((ROOT / case["verification_lock"]).read_text(encoding="utf-8"))
        assert lock["format"] == "livingproof-verification-lock/0.2.0"
        assert lock["robot"]["repository"] == case["repository"]
        assert lock["robot"]["commit"] == case["ref"]
        assert json.loads(case["configurations"]) == lock["robot"]["configurations"]
        assert case["artifact_prefix"] == f"scenario-e2e-{case['id']}-"
        scenarios[case["id"]] = lock["scenario"].split("@")[0]
    assert "walk-hallway" in scenarios.values()
    assert any(s.startswith("walk-corner") for s in scenarios.values())
    expected = json.loads(EXPECTED.read_text(encoding="utf-8"))["cases"]
    assert set(expected) == set(ids)
    unsupported = [
        case_id
        for case_id, artifacts in expected.items()
        if any(
            value == "no trial: precondition scenario_supported unmet"
            for files in artifacts.values()
            if isinstance(files, dict)
            for value in files.values()
        )
    ]
    assert unsupported, "no case expects the unsupported-robot note"
    assert scenarios[unsupported[0]].startswith("walk-corner")


def test_resolved_pins_are_released_refs():
    for case in _cases():
        assert re.fullmatch(r"[0-9a-f]{40}", case["verifier_commit"])
        assert re.fullmatch(
            r"ghcr\.io/living-proof-labs/capability-verifier-hallway:\d+\.\d+\.\d+@sha256:[0-9a-f]{64}",
            case["verifier_image"],
        )
        assert re.fullmatch(
            r"ghcr\.io/living-proof-labs/livingproof-capability-report:\d+\.\d+\.\d+@sha256:[0-9a-f]{64}",
            case["reporter_image"],
        )
    w = _jobs()["scenario-e2e"]["with"]
    for key in ("verifier-commit", "verifier-image", "reporter-image"):
        assert w[key] == "${{ matrix." + key.replace("-", "_") + " }}", key


def test_the_check_job_gates_verify_and_the_release():
    jobs = _jobs()
    check = jobs["scenario-e2e-check"]
    assert check["needs"] == "scenario-e2e"
    assert check["if"] == "${{ !cancelled() }}"
    text = json.dumps(check["steps"])
    assert "check_scenario_e2e.py" in text
    assert "needs.scenario-e2e.result" in text
    gate = jobs["verification-gate"]
    e2e = {"scenario-e2e-plan", "scenario-e2e", "scenario-e2e-check"}
    assert e2e <= set(gate["needs"])
    allowed = json.loads(gate["env"]["ALLOWED_SKIPS"])
    assert not any(e2e & set(v) for v in allowed.values())
    assert "scenario-e2e-check" in jobs["release"]["needs"]


def _write(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")


def _result(trial, steps):
    return {
        "format": "livingproof-evaluator-result/1.1.0",
        "scenario": {
            "trial_id": trial,
            "steps": [{"id": i, "verdict": v, "summary": "s"} for i, v in steps],
        },
    }


@pytest.fixture
def artifacts(tmp_path):
    root = tmp_path / "artifacts"
    base = root / "scenario-e2e-hall-evaluator-results-livingproof-scenario-stock"
    _write(
        base / "livingproof-scenario/stock-01.json",
        _result("stock-01", [("hallway-exit-reached", "PASS"), ("hallway-fall", "PASS")]),
    )
    (base / "livingproof-scenario/thresholds.json").write_text("{}", encoding="utf-8")
    note = root / "scenario-e2e-none-evaluator-results-livingproof-scenario-stock"
    note.mkdir(parents=True)
    (note / "UNSUPPORTED.txt").write_text(
        "no trial: precondition scenario_supported unmet\n", encoding="utf-8"
    )
    report = root / "scenario-e2e-hall-capability-report-stock"
    report.mkdir(parents=True)
    (report / "index.html").write_text("<html></html>", encoding="utf-8")
    return root


EXPECTED_SMALL = {
    "format": "capability-verifier-scenario-e2e/0.1",
    "cases": {
        "hall": {
            "evaluator-results-livingproof-scenario-stock": {
                "livingproof-scenario/stock-01.json": {
                    "hallway-exit-reached": "PASS",
                    "hallway-fall": "PASS",
                },
                "livingproof-scenario/thresholds.json": "file",
            },
            "capability-report-stock": "present",
        },
        "none": {
            "evaluator-results-livingproof-scenario-stock": {
                "UNSUPPORTED.txt": "no trial: precondition scenario_supported unmet"
            }
        },
    },
}


def test_checker_passes_on_the_expected_cards(artifacts):
    assert _checker().problems(EXPECTED_SMALL, artifacts, "success") == []


def test_checker_fails_on_a_failed_scenario_job(artifacts):
    found = _checker().problems(EXPECTED_SMALL, artifacts, "failure")
    assert found and "scenario-e2e" in found[0] and "failure" in found[0]


def test_checker_fails_on_a_changed_verdict(artifacts):
    path = (
        artifacts
        / "scenario-e2e-hall-evaluator-results-livingproof-scenario-stock"
        / "livingproof-scenario/stock-01.json"
    )
    _write(path, _result("stock-01", [("hallway-exit-reached", "FAIL"), ("hallway-fall", "PASS")]))
    found = _checker().problems(EXPECTED_SMALL, artifacts, "success")
    assert any("hallway-exit-reached" in p and "FAIL" in p for p in found), found


def test_checker_fails_on_a_graded_unsupported_run(artifacts):
    base = artifacts / "scenario-e2e-none-evaluator-results-livingproof-scenario-stock"
    (base / "UNSUPPORTED.txt").unlink()
    _write(base / "livingproof-scenario/stock-01.json", _result("stock-01", [("x", "FAIL")]))
    found = _checker().problems(EXPECTED_SMALL, artifacts, "success")
    assert any("UNSUPPORTED.txt" in p for p in found), found
    assert any("stock-01.json" in p and "unexpected" in p for p in found), found


def test_checker_fails_on_a_missing_artifact_or_report(artifacts):
    import shutil

    shutil.rmtree(artifacts / "scenario-e2e-hall-capability-report-stock")
    found = _checker().problems(EXPECTED_SMALL, artifacts, "success")
    assert any("capability-report-stock" in p for p in found), found


def test_checker_fails_on_an_unexpected_artifact(artifacts):
    extra = artifacts / "scenario-e2e-none-evaluator-results-livingproof-scenario-media-stock"
    extra.mkdir()
    (extra / "NO-MEDIA-RESULTS.txt").write_text("no world document\n", encoding="utf-8")
    stray = artifacts / "scenario-e2e-other-capability-report-stock"
    stray.mkdir()
    found = _checker().problems(EXPECTED_SMALL, artifacts, "success")
    assert any("scenario-media-stock is unexpected" in p for p in found), found
    assert any("belongs to no expected case" in p for p in found), found


def test_plan_refuses_a_missing_lock_or_no_scenario_line(tmp_path):
    (tmp_path / "cases.json").write_text(
        json.dumps(
            {
                "cases": [
                    {
                        "id": "x",
                        "verification_lock": "x.lock.json",
                        "artifact_prefix": "scenario-e2e-x-",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "evaluators.txt").write_text(
        "Living-Proof-Labs/livingproof-evaluator-run@v1.12.0/livingproof-evaluator.json\n",
        encoding="utf-8",
    )
    with pytest.raises(SystemExit, match="caller lock x.lock.json is missing"):
        _checker().plan(tmp_path, tmp_path)
    (tmp_path / "x.lock.json").write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit, match="no livingproof-evaluator-scenario line"):
        _checker().plan(tmp_path, tmp_path)


def test_checker_fails_on_a_renamed_step(artifacts):
    path = (
        artifacts
        / "scenario-e2e-hall-evaluator-results-livingproof-scenario-stock"
        / "livingproof-scenario/stock-01.json"
    )
    _write(path, _result("stock-01", [("corner-exit-reached", "PASS"), ("hallway-fall", "PASS")]))
    found = _checker().problems(EXPECTED_SMALL, artifacts, "success")
    assert any("corner-exit-reached" in p for p in found), found
