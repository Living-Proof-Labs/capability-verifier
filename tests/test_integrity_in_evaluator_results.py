# SPDX-License-Identifier: Apache-2.0
"""Run Integrity's result is stored with every other evaluator's results (#329).

There is no separate ``assessment.integrity_results`` slot. A run-level result is
appended once to the ordinary ``evaluator_results`` list of the first trial result
of each assessment run, which is the list the reporter reads for every evaluator.
A failed integrity result is retained without changing any run conclusion or robot grade.
"""

from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path

from capability_verifier import evaluators
from capability_verifier.collect import collect

BUNDLE = Path(__file__).parent / "fixtures" / "g1-playground-bundle"
WHEN = "2026-11-17T08:00:00Z"
# The fixture bundle's one assessment run. An integrity result attaches only to the
# run its integrity.run.id names (#329).
PLAYGROUND_RUN = "walk-hallway-unitree-g1-playground-20261112T051141Z"
ID = "livingproof-run-integrity"


def _bundle(tmp_path: Path) -> dict:
    dest = tmp_path / "bundle"
    shutil.copytree(BUNDLE, dest)
    return json.loads((dest / "manifest.json").read_text(encoding="utf-8"))


def _integrity(*, ok: bool) -> dict:
    run = {
        "id": PLAYGROUND_RUN,
        "test_system_status": "COMPLETED" if ok else "ERROR",
        "success": ok,
    }
    return {
        "format": "livingproof-evaluator-result/1.1.0",
        "evaluator": {
            "id": ID,
            "version": "1.0.0",
            "kind": "integrity",
            "execution": "deterministic",
            "display_name": "Run Integrity",
            "publisher": "Living Proof Labs",
        },
        "inputs": [],
        "timestamps": {"started_at": WHEN, "completed_at": WHEN},
        "integrity": {"run": run, "trials": [], "checks": []},
    }


def _write(directory: Path, document: dict) -> None:
    dest = directory / "evaluator-results-livingproof-run-integrity-playground"
    dest.mkdir(parents=True)
    (dest / "result.json").write_text(json.dumps(document) + "\n", encoding="utf-8")


def _ordinary(bundle: dict) -> list[dict]:
    """Every evaluator result in the ordinary per-trial lists."""
    return [
        document
        for result in bundle["results"]
        for document in result.get("evaluator_results") or []
    ]


def _grades(bundle: dict) -> tuple:
    return (
        [run["grade"] for run in bundle["assessment"]["runs"]],
        [result["decision"]["status"] for result in bundle["results"]],
    )


def _assert_ordinary(bundle: dict, document: dict) -> None:
    assert "integrity_results" not in bundle["assessment"]
    stored = [doc for doc in _ordinary(bundle) if doc.get("evaluator", {}).get("id") == ID]
    assert stored == [document] * len(bundle["assessment"]["runs"])
    by_id = {result["id"]: result for result in bundle["results"]}
    for run in bundle["assessment"]["runs"]:
        first = by_id[run["result_ids"][0]]
        assert document in first["evaluator_results"]


def test_collected_integrity_result_is_in_the_ordinary_list(tmp_path):
    bundle = _bundle(tmp_path)
    grades = _grades(bundle)
    assessment = copy.deepcopy(bundle["assessment"])
    document = _integrity(ok=True)
    downloads = tmp_path / "downloads"
    _write(downloads, document)
    collect(bundle, downloads)
    _assert_ordinary(bundle, document)
    assert _grades(bundle) == grades
    assert bundle["assessment"] == assessment


def test_failed_integrity_result_is_ordinary_and_preserves_run_assessment(tmp_path):
    bundle = _bundle(tmp_path)
    grades = _grades(bundle)
    assessment = copy.deepcopy(bundle["assessment"])
    document = _integrity(ok=False)
    downloads = tmp_path / "downloads"
    _write(downloads, document)
    collect(bundle, downloads)
    _assert_ordinary(bundle, document)
    assert _grades(bundle) == grades
    assert bundle["assessment"] == assessment


def test_declared_integrity_result_is_placed_in_the_ordinary_list(tmp_path):
    bundle = _bundle(tmp_path)
    grades = _grades(bundle)
    assessment = copy.deepcopy(bundle["assessment"])
    document = _integrity(ok=False)
    evaluators.PLACERS["integrity"](bundle, [copy.deepcopy(document)])
    _assert_ordinary(bundle, document)
    assert _grades(bundle) == grades
    assert bundle["assessment"] == assessment
