# SPDX-License-Identifier: Apache-2.0
"""Run Integrity's result is stored once per assessment run (#329).

The first trial result of each run carries one copy, in the ordinary
``evaluator_results`` list, whether the run has one trial or several and whether
the result comes from collected files or the declared loader. Runs that share a
first trial store it once. A bundle with no trial results, or a not-run or
refused record, never brings back an ``integrity_results`` slot, and a failure
still marks every run INCONCLUSIVE. The pinned reporter shows the same report
from the ordinary list as it did from the old slot.
"""

from __future__ import annotations

import copy
import json

import pytest
from test_collect_integrity import _bundle, _integrity, _robot_grades, _write

from capability_verifier import evaluators
from capability_verifier.collect import _attach_not_run, collect

ID = "example-integrity"


def _two_runs(bundle: dict) -> dict:
    """Split the fixture's one run into run A (first trial) and run B (the rest)."""
    run = bundle["assessment"]["runs"][0]
    first, rest = copy.deepcopy(run), copy.deepcopy(run)
    first["run_id"], first["result_ids"] = "run-a", run["result_ids"][:1]
    rest["run_id"], rest["result_ids"] = "run-b", run["result_ids"][1:]
    bundle["assessment"]["runs"] = [first, rest]
    return bundle


def _copies(bundle: dict) -> dict[str, int]:
    return {
        result["id"]: sum(
            1
            for document in result.get("evaluator_results") or []
            if document.get("evaluator", {}).get("id") == ID
        )
        for result in bundle["results"]
    }


def _bound(run_id: str, *, ok: bool) -> dict:
    """A result for one run: it attaches only to the run its integrity.run.id names."""
    document = _integrity(ID, ok=ok)
    document["integrity"]["run"]["id"] = run_id
    return document


def _place(bundle: dict, document: dict | list[dict], tmp_path, how: str) -> None:
    documents = document if isinstance(document, list) else [document]
    if how == "collected":
        downloads = tmp_path / "downloads"
        for index, item in enumerate(documents):
            _write(downloads, f"evaluator-results-{ID}-playground-{index}", item)
        collect(bundle, downloads)
    else:
        evaluators.PLACERS["integrity"](bundle, copy.deepcopy(documents))


@pytest.mark.parametrize("how", ["collected", "declared"])
@pytest.mark.parametrize("ok", [True, False])
def test_each_run_gets_one_copy_on_its_first_trial(ok, how, tmp_path):
    bundle = _two_runs(_bundle(tmp_path)[0])
    grades = _robot_grades(bundle)
    _place(bundle, [_bound("run-a", ok=ok), _bound("run-b", ok=ok)], tmp_path, how)
    assert "integrity_results" not in bundle["assessment"]
    first_trials = {run["result_ids"][0] for run in bundle["assessment"]["runs"]}
    assert len(first_trials) == 2
    assert _copies(bundle) == {
        result["id"]: int(result["id"] in first_trials) for result in bundle["results"]
    }
    assert _robot_grades(bundle) == grades
    conclusions = [run.get("conclusion") for run in bundle["assessment"]["runs"]]
    assert conclusions == ([None, None] if ok else ["INCONCLUSIVE", "INCONCLUSIVE"])


def test_runs_sharing_a_first_trial_store_it_once(tmp_path):
    bundle = _two_runs(_bundle(tmp_path)[0])
    runs = bundle["assessment"]["runs"]
    runs[1]["result_ids"] = [runs[0]["result_ids"][0], *runs[1]["result_ids"]]
    evaluators.PLACERS["integrity"](bundle, [_bound("run-b", ok=True)])
    assert sum(_copies(bundle).values()) == 1
    assert _copies(bundle)[runs[0]["result_ids"][0]] == 1


def test_a_bundle_with_no_trial_results_never_brings_back_the_slot(tmp_path):
    bundle = _two_runs(_bundle(tmp_path)[0])
    bundle["results"] = []
    for run in bundle["assessment"]["runs"]:
        run["result_ids"] = []
    # The result names a run of this bundle; that run just has no trial to carry it.
    evaluators.PLACERS["integrity"](bundle, [_bound("run-a", ok=False)])
    assert "integrity_results" not in bundle["assessment"]
    assert [run["conclusion"] for run in bundle["assessment"]["runs"]] == ["INCONCLUSIVE"] * 2


@pytest.mark.parametrize("refused", [False, True])
def test_a_not_run_or_refused_record_adds_no_result_document(refused, tmp_path):
    bundle = _two_runs(_bundle(tmp_path)[0])
    grades = _robot_grades(bundle)
    _attach_not_run(bundle, "failure", "no result", evaluator=ID, refused=refused)
    assessment = bundle["assessment"]
    assert "integrity_results" not in assessment
    assert assessment["integrity_not_run"]["evaluator"] == ID
    assert assessment["integrity_not_run"].get("refused", False) is refused
    assert sum(_copies(bundle).values()) == 0
    assert [run["conclusion"] for run in assessment["runs"]] == ["INCONCLUSIVE"] * 2
    assert _robot_grades(bundle) == grades


@pytest.mark.parametrize("ok", [True, False])
def test_the_reporter_shows_the_same_report_as_from_the_old_slot(ok, tmp_path):
    from livingproof_capability_report.assessed import report_from_bundle
    from livingproof_capability_report.core import load_bundle, render

    bundle, dest = _bundle(tmp_path)
    manifest = dest / "manifest.json"
    document = _integrity(ID, ok=ok)
    document["integrity"]["run"]["id"] = bundle["assessment"]["runs"][0]["run_id"]
    old = copy.deepcopy(bundle)
    old["assessment"]["integrity_results"] = {ID: copy.deepcopy(document)}
    if not ok:
        for run in old["assessment"]["runs"]:
            run["conclusion"] = "INCONCLUSIVE"
    _place(bundle, document, tmp_path, "collected")
    pages = []
    for shape in (old, bundle):
        manifest.write_text(json.dumps(shape, indent=2) + "\n", encoding="utf-8")
        pages.append(render(report_from_bundle(load_bundle(manifest)), "markdown"))
    assert "Run Integrity" in pages[1]
    assert pages[1] == pages[0]
