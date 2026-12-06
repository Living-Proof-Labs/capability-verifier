# SPDX-License-Identifier: Apache-2.0
"""An ungraded 1.1.0 bundle from an evidence manifest, with no simulator (#340).

The bundle lists one result per recorded trial, with that trial's file as evidence.
It carries no decision, no grade and no scenario assessment. The pinned reporter
renders it, and collected advisory results append onto it.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from livingproof_capability_report.assessed import report_from_bundle
from livingproof_capability_report.core import load_bundle, render, validate_bundle

from capability_verifier.collect import collect
from capability_verifier.ungraded_bundle import main

ADVISORY = Path(__file__).parent / "fixtures" / "advisory" / "battery-thermal"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
IDENTITY = {
    "run_id": "mock-robot-stock",
    "spec": {
        "repository": "Living-Proof-Labs/verification-reports-action",
        "tag": "v0.0.0",
        "commit": "0" * 40,
        "capability": "placeholder-recording",
        "revision": "0.0.0",
    },
    "system": {"id": "mock-robot/stock", "version": "0.0.0"},
    "environment": {"id": "placeholder", "version": "0.0.0"},
}
# Keys a grade, a decision or a scenario assessment would bring.
GRADED = {
    "decision",
    "grade",
    "k",
    "n",
    "required_passes",
    "interval",
    "wilson95",
    "rationale",
    "failures",
    "primary_failure",
    "conclusion",
}


def _recording(root: Path, trials: int = 2) -> Path:
    root.mkdir(parents=True)
    results = []
    for index in range(1, trials + 1):
        data = f'{{"format": "placeholder-observation/0", "trial": {index}}}\n'.encode()
        name = f"trial-{index}/observation.json"
        (root / name).parent.mkdir(parents=True)
        (root / name).write_bytes(data)
        results.append({"index": index, "path": name, "sha256": hashlib.sha256(data).hexdigest()})
    manifest = root / "manifest.json"
    manifest.write_text(
        json.dumps({"format": "livingproof-hallway-evidence/2.0.0", "trials": {"results": results}})
    )
    return manifest


def _identity(root: Path, identity: dict = IDENTITY) -> Path:
    path = root / "identity.json"
    path.write_text(json.dumps(identity))
    return path


def _build(tmp_path, monkeypatch, manifest=None, identity=None) -> tuple[int, Path]:
    monkeypatch.setenv("LIVINGPROOF_VERIFIER_VERSION", "4.3.0")
    monkeypatch.setenv("SOURCE_COMMIT", COMMIT)
    manifest = manifest or _recording(tmp_path / "recording")
    identity = identity or _identity(tmp_path)
    out = tmp_path / "bundle"
    return main([str(manifest), str(identity), str(out)]), out


def _keys(value) -> set:
    if isinstance(value, dict):
        return set(value) | set().union(*(_keys(v) for v in value.values()))
    if isinstance(value, list):
        return set().union(*(_keys(v) for v in value)) if value else set()
    return set()


def test_one_result_per_trial_with_its_file_as_evidence(tmp_path, monkeypatch):
    code, out = _build(tmp_path, monkeypatch)
    assert code == 0
    bundle = json.loads((out / "manifest.json").read_text())
    assert bundle["schema_version"] == "1.1.0"
    assert bundle["producer"] == {"id": "capability-verifier", "version": "4.3.0", "commit": COMMIT}
    assert [r["id"] for r in bundle["results"]] == ["trial-1", "trial-2"]
    for index, result in enumerate(bundle["results"], 1):
        assert result["spec"] == IDENTITY["spec"]
        assert result["system"] == IDENTITY["system"]
        assert result["environment"] == IDENTITY["environment"]
        assert result["assessments"] == []
        assert result["original_result"] == {"index": index}
        [evidence] = result["evidence"]
        path = out / evidence["path"]
        assert evidence["path"] == f"evidence/trial-{index}/observation.json"
        assert hashlib.sha256(path.read_bytes()).hexdigest() == evidence["sha256"]
    validate_bundle(bundle)


def test_the_bundle_has_no_decision_grade_or_scenario_assessment(tmp_path, monkeypatch):
    code, out = _build(tmp_path, monkeypatch)
    assert code == 0
    bundle = json.loads((out / "manifest.json").read_text())
    assessment = bundle["assessment"]
    assert assessment["decisions"] == []
    [run] = assessment["runs"]
    assert run["run_id"] == "mock-robot-stock"
    assert run["result_ids"] == ["trial-1", "trial-2"]
    assert not GRADED & _keys(bundle), sorted(GRADED & _keys(bundle))
    assert all(result["assessments"] == [] for result in bundle["results"])


def test_the_pinned_reporter_renders_it_and_advisory_results_append(tmp_path, monkeypatch):
    code, out = _build(tmp_path, monkeypatch)
    assert code == 0
    bundle = json.loads((out / "manifest.json").read_text())
    results = tmp_path / "results"
    (results / "battery-thermal").mkdir(parents=True)
    shutil.copy(ADVISORY / "result.json", results / "battery-thermal" / "result.json")
    shutil.copy(ADVISORY / "notes.txt", results / "battery-thermal" / "notes.txt")
    collect(bundle, results, tmp_path / "reports")
    assert "battery-thermal" in bundle["assessment"]["advisory_results"]
    assert not GRADED & _keys(bundle)
    (out / "manifest.json").write_text(json.dumps(bundle))
    report = report_from_bundle(load_bundle(out / "manifest.json"))
    for fmt in ("html", "markdown", "json"):
        assert render(report, fmt)


def test_the_bundle_names_no_grading_policy_or_aggregation(tmp_path, monkeypatch):
    # Nothing grades it, so a policy or an aggregation would be made up (#340, cr#271).
    code, out = _build(tmp_path, monkeypatch)
    assert code == 0
    bundle = json.loads((out / "manifest.json").read_text())
    assert not {"policy", "aggregation"} & _keys(bundle), bundle["assessment"]
    report = report_from_bundle(load_bundle(out / "manifest.json"))
    assert "policy" not in report
    page = render(report, "html")
    assert "<dt>Policy</dt>" not in page and "<dt>Aggregation</dt>" not in page
    assert "Policy:" not in render(report, "table")


@pytest.mark.parametrize("problem", ["missing", "digest", "no-trials", "format", "identity"])
def test_it_refuses_and_writes_nothing(tmp_path, monkeypatch, problem):
    manifest = _recording(tmp_path / "recording")
    document = json.loads(manifest.read_text())
    identity = json.loads(json.dumps(IDENTITY))
    if problem == "missing":
        (manifest.parent / "trial-2/observation.json").unlink()
    elif problem == "digest":
        (manifest.parent / "trial-1/observation.json").write_bytes(b"other bytes\n")
    elif problem == "no-trials":
        document["trials"]["results"] = []
    elif problem == "format":
        document["format"] = "livingproof-hallway-evidence/9.0.0"
    else:
        identity["spec"]["tag"] = "main"
    manifest.write_text(json.dumps(document))
    code, out = _build(tmp_path, monkeypatch, manifest, _identity(tmp_path, identity))
    assert code != 0
    assert not out.exists()


def test_a_listed_path_outside_the_recording_is_refused(tmp_path, monkeypatch):
    manifest = _recording(tmp_path / "recording")
    (tmp_path / "secret.json").write_text("{}\n")
    document = json.loads(manifest.read_text())
    document["trials"]["results"][0]["path"] = "../secret.json"
    document["trials"]["results"][0]["sha256"] = hashlib.sha256(b"{}\n").hexdigest()
    manifest.write_text(json.dumps(document))
    code, out = _build(tmp_path, monkeypatch, manifest)
    assert code != 0
    assert not out.exists()


def test_it_runs_as_a_module(tmp_path):
    manifest = _recording(tmp_path / "recording")
    out = tmp_path / "bundle"
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "capability_verifier.ungraded_bundle",
            str(manifest),
            str(_identity(tmp_path)),
            str(out),
        ],
        env={
            "LIVINGPROOF_VERIFIER_VERSION": "dev",
            "SOURCE_COMMIT": COMMIT,
            "PATH": "/usr/bin:/bin",
            # The Action runs the verifier from its checkout with PYTHONPATH=src.
            "PYTHONPATH": str(Path(__file__).parents[1] / "src"),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    bundle = json.loads((out / "manifest.json").read_text())
    assert bundle["producer"]["version"] == "0.0.0"
