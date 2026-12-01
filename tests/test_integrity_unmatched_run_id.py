# SPDX-License-Identifier: Apache-2.0
"""An integrity result whose run id names no assessment run attaches to no run (#329).

A result bound to a run by ``integrity.run.id`` goes only onto that run's first
trial result. A result whose run id matches no run's ``run_id`` appears on no run
(Rivet, 30 Nov). Neither a failed unmatched result nor a failed bound result
changes any run conclusion or grade. Both kinds can arrive together.
"""

from __future__ import annotations

import copy

import pytest
from test_collect_integrity import _bundle, _integrity, _robot_grades, _write
from test_integrity_once_per_run import _two_runs

from capability_verifier import evaluators
from capability_verifier.collect import collect

BOUND = "example-integrity"
UNBOUND = "example-integrity-2"


def _document(evaluator_id: str, run_id: str, *, ok: bool) -> dict:
    document = _integrity(evaluator_id, ok=ok)
    document["integrity"]["run"]["id"] = run_id
    return document


def _place(bundle: dict, documents: list[dict], tmp_path, how: str) -> None:
    if how == "collected":
        downloads = tmp_path / "downloads"
        for index, document in enumerate(documents):
            _write(downloads, f"evaluator-results-x{index}-playground", document)
        collect(bundle, downloads)
    else:
        evaluators.PLACERS["integrity"](bundle, copy.deepcopy(documents))


def _placed(bundle: dict) -> dict[str, list[str]]:
    by_id = {result["id"]: result for result in bundle["results"]}
    return {
        run["run_id"]: [
            document["evaluator"]["id"]
            for result_id in run["result_ids"]
            for document in by_id[result_id].get("evaluator_results") or []
            if document.get("evaluator", {}).get("kind") == "integrity"
        ]
        for run in bundle["assessment"]["runs"]
    }


@pytest.mark.parametrize("how", ["collected", "declared"])
def test_a_run_id_that_names_no_run_appears_on_no_run(how, tmp_path):
    bundle = _two_runs(_bundle(tmp_path)[0])
    _place(bundle, [_document(UNBOUND, "no-such-run", ok=True)], tmp_path, how)
    assert _placed(bundle) == {"run-a": [], "run-b": []}
    assert "integrity_results" not in bundle["assessment"]


@pytest.mark.parametrize("how", ["collected", "declared"])
@pytest.mark.parametrize("ok", [True, False])
def test_bound_and_unmatched_results_together(ok, how, tmp_path):
    bundle = _two_runs(_bundle(tmp_path)[0])
    grades = _robot_grades(bundle)
    assessment = copy.deepcopy(bundle["assessment"])
    documents = [
        _document(BOUND, "run-a", ok=ok),
        _document(UNBOUND, "no-such-run", ok=True),
    ]
    _place(bundle, documents, tmp_path, how)
    assert _placed(bundle) == {"run-a": [BOUND], "run-b": []}
    assert bundle["assessment"] == assessment
    assert _robot_grades(bundle) == grades
    by_id = {result["id"]: result for result in bundle["results"]}
    first = by_id[bundle["assessment"]["runs"][0]["result_ids"][0]]
    assert first["evaluator_results"] == [documents[0]]


@pytest.mark.parametrize("how", ["collected", "declared"])
def test_a_failed_result_that_names_no_run_changes_no_run(how, tmp_path):
    bundle = _two_runs(_bundle(tmp_path)[0])
    grades = _robot_grades(bundle)
    before = copy.deepcopy(bundle["assessment"]["runs"])
    _place(bundle, [_document(UNBOUND, "no-such-run", ok=False)], tmp_path, how)
    assert _placed(bundle) == {"run-a": [], "run-b": []}
    assert bundle["assessment"]["runs"] == before
    assert [run.get("conclusion") for run in bundle["assessment"]["runs"]] == [None, None]
    assert _robot_grades(bundle) == grades
