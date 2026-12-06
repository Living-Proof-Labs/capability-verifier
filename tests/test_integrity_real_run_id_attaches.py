# SPDX-License-Identifier: Apache-2.0
"""A real Run Integrity result attaches to the run it came from (#329).

An integrity result attaches only to the assessment run whose ``run_id`` is its
``integrity.run.id``, and to no run when none matches. This checks that a real
result from a real lpv run names its bundle's run, so the card is not dropped:
it lands once, on that run's first trial result, by both placement paths.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from capability_verifier import evaluators
from capability_verifier.collect import collect

REAL = Path(__file__).parent / "fixtures" / "real-report" / "lpv-run-44948999708-corner-left"
RESULT = REAL / "evaluator-results" / "run-integrity" / "livingproof-run-integrity" / "result.json"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _current_format(document: dict) -> dict:
    """The recorded result in the contract's current format: no evaluator kind, result/2."""
    current = copy.deepcopy(document)
    del current["evaluator"]["kind"]
    current["format"] = "livingproof-evaluator-result/2.0.0"
    return current


def _integrity_on(result: dict) -> list[str]:
    return [
        document["evaluator"]["id"]
        for document in result.get("evaluator_results") or []
        if "integrity" in document
    ]


@pytest.mark.parametrize("how", ["collected", "declared"])
def test_a_real_run_integrity_result_lands_on_its_run(how, tmp_path):
    bundle = _load(REAL / "verified" / "bundle" / "manifest.json")
    document = _current_format(_load(RESULT))
    (run,) = bundle["assessment"]["runs"]
    assert document["integrity"]["run"]["id"] == run["run_id"]
    for result in bundle["results"]:
        result["evaluator_results"] = [
            entry for entry in result.get("evaluator_results") or [] if "integrity" not in entry
        ]
    if how == "collected":
        downloads = tmp_path / "downloads" / "evaluator-results-livingproof-run-integrity"
        downloads.mkdir(parents=True)
        (downloads / "result.json").write_text(json.dumps(document), encoding="utf-8")
        collect(bundle, tmp_path / "downloads")
    else:
        evaluators.PLACERS["integrity"](bundle, [copy.deepcopy(document)])
    placed = {result["id"]: _integrity_on(result) for result in bundle["results"]}
    first = run["result_ids"][0]
    assert placed[first] == [document["evaluator"]["id"]]
    assert all(ids == [] for result_id, ids in placed.items() if result_id != first)
    assert "integrity_results" not in bundle["assessment"]
