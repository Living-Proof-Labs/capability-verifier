# SPDX-License-Identifier: Apache-2.0
"""Reviewer coverage for run-level integrity collection (livingproof-evaluator-run#3, #141).

A failed integrity result changes only the stored integrity result: the robot's decisions and every other bundle field
stay byte-for-byte. A run-level result alone invents no other per-trial evaluator result (#329).
Integrity-only collection succeeds and writes no Scenario card. A stray
trial result that does not append still fails, even when an integrity
result is present.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
import test_collect_integrity as base

from capability_verifier.collect import collect, main


def _write(directory: Path, document: dict) -> None:
    dest = directory / "livingproof-run-integrity"
    dest.mkdir(parents=True)
    (dest / "result.json").write_text(json.dumps(document), encoding="utf-8")


def _strip_integrity(bundle: dict) -> dict:
    bundle = copy.deepcopy(bundle)
    for result in bundle.get("results") or []:
        entries = [
            document
            for document in result.get("evaluator_results") or []
            if document.get("evaluator", {}).get("kind") != "integrity"
        ]
        if entries:
            result["evaluator_results"] = entries
        else:
            result.pop("evaluator_results", None)
    return bundle


@pytest.mark.parametrize("conclusion", [None, "PASS", "INCONCLUSIVE"])
def test_failed_integrity_changes_only_stored_integrity(tmp_path, conclusion):
    bundle, _ = base._bundle(tmp_path)
    assert (bundle.get("assessment") or {}).get("runs"), "fixture needs assessment runs"
    if conclusion is not None:
        for run in bundle["assessment"]["runs"]:
            run["conclusion"] = conclusion
    before = copy.deepcopy(bundle)
    results = tmp_path / "results"
    _write(results, base._integrity("livingproof-run-integrity", ok=False))
    after = collect(bundle, results)
    assert after["assessment"]["runs"] == before["assessment"]["runs"]
    assert (
        base.stored_by_id(after)["livingproof-run-integrity"]["integrity"]["run"][
            "test_system_status"
        ]
        == "ERROR"
    )
    assert _strip_integrity(after) == _strip_integrity(before), "robot fields changed"


def test_integrity_result_alone_does_not_invent_trial_results(tmp_path):
    """Integrity-only is a valid run: no Scenario card is invented (#292)."""
    bundle, dest = base._bundle(tmp_path)
    manifest = dest / "manifest.json"
    assert any(isinstance(result, dict) for result in bundle["results"])
    results = tmp_path / "results"
    _write(results, base._integrity("livingproof-run-integrity", ok=True))
    assert main([str(manifest), str(results), str(tmp_path / "reports")]) == 0
    stored = json.loads(manifest.read_text(encoding="utf-8"))
    placed = [doc for result in stored["results"] for doc in result.get("evaluator_results") or []]
    assert [doc["evaluator"]["id"] for doc in placed] == ["livingproof-run-integrity"]
    assert "livingproof-run-integrity" in base.stored_by_id(stored)


def test_integrity_result_does_not_hide_unappended_trial_results(tmp_path):
    """A skipped trial file still fails collection, even with an integrity result."""
    _bundle, dest = base._bundle(tmp_path)
    manifest = dest / "manifest.json"
    original = manifest.read_bytes()
    results = tmp_path / "results"
    _write(results, base._integrity("livingproof-run-integrity", ok=True))
    stray = results / "livingproof-scenario"
    stray.mkdir()
    (stray / "other-trial.json").write_text(
        json.dumps(
            {
                "format": "livingproof-evaluator-result/1.1.0",
                "evaluator": {"id": "livingproof-scenario", "kind": "scenario"},
                "scenario": {"trial_id": "not-in-this-bundle"},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    assert main([str(manifest), str(results), str(tmp_path / "reports")]) == 1
    assert manifest.read_bytes() == original
