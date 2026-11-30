# SPDX-License-Identifier: Apache-2.0
"""In a bundle with several runs, each run carries only its own integrity result (#329).

A run-level result names its run in ``integrity.run.id``. It goes onto the first
trial result of the assessment run with that ``run_id`` and onto no other run's.
"""

from __future__ import annotations

import copy

import pytest
from test_collect_integrity import _bundle, _integrity, _write
from test_integrity_once_per_run import ID, _two_runs

from capability_verifier import evaluators
from capability_verifier.collect import collect


def _bound(run_id: str, *, ok: bool) -> dict:
    document = _integrity(ID, ok=ok)
    document["integrity"]["run"]["id"] = run_id
    return document


def _run_ids_on(result: dict) -> list[str]:
    return [
        document["integrity"]["run"]["id"]
        for document in result.get("evaluator_results") or []
        if document.get("evaluator", {}).get("id") == ID
    ]


@pytest.mark.parametrize("how", ["collected", "declared"])
def test_each_run_shows_only_its_own_integrity_result(how, tmp_path):
    bundle = _two_runs(_bundle(tmp_path)[0])
    documents = [_bound("run-a", ok=True), _bound("run-b", ok=False)]
    if how == "collected":
        downloads = tmp_path / "downloads"
        _write(downloads, f"evaluator-results-{ID}-a", documents[0])
        _write(downloads, f"evaluator-results-{ID}-b", documents[1])
        collect(bundle, downloads)
    else:
        evaluators.PLACERS["integrity"](bundle, copy.deepcopy(documents))
    by_id = {result["id"]: result for result in bundle["results"]}
    placed = {
        run["run_id"]: _run_ids_on(by_id[run["result_ids"][0]])
        for run in bundle["assessment"]["runs"]
    }
    assert placed == {"run-a": ["run-a"], "run-b": ["run-b"]}
    assert "integrity_results" not in bundle["assessment"]
