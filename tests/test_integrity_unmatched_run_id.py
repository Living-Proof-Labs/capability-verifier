# SPDX-License-Identifier: Apache-2.0
"""An integrity result whose run id names no assessment run keeps Decision 1 (#329).

A result bound to a run by ``integrity.run.id`` goes only onto that run's first
trial result. A result whose run id matches no run's ``run_id`` still goes once
onto every run's first trial result. Both kinds can arrive together, and a
failed result still marks every run INCONCLUSIVE.
"""

from __future__ import annotations

import copy

import pytest
from test_collect_integrity import _bundle, _integrity, _write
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
def test_a_run_id_that_names_no_run_goes_on_every_run(how, tmp_path):
    bundle = _two_runs(_bundle(tmp_path)[0])
    _place(bundle, [_document(UNBOUND, "no-such-run", ok=True)], tmp_path, how)
    assert _placed(bundle) == {"run-a": [UNBOUND], "run-b": [UNBOUND]}
    assert "integrity_results" not in bundle["assessment"]


@pytest.mark.parametrize("how", ["collected", "declared"])
@pytest.mark.parametrize("ok", [True, False])
def test_bound_and_unmatched_results_together(ok, how, tmp_path):
    bundle = _two_runs(_bundle(tmp_path)[0])
    documents = [
        _document(BOUND, "run-a", ok=ok),
        _document(UNBOUND, "no-such-run", ok=True),
    ]
    _place(bundle, documents, tmp_path, how)
    assert _placed(bundle) == {"run-a": [BOUND, UNBOUND], "run-b": [UNBOUND]}
    conclusions = [run.get("conclusion") for run in bundle["assessment"]["runs"]]
    assert conclusions == ([None, None] if ok else ["INCONCLUSIVE", "INCONCLUSIVE"])
