# SPDX-License-Identifier: Apache-2.0
"""The verifier's assessment carries no display-only failure summary or worst values (#324).

The verifier used to add ``failure_summary`` and ``worst`` to each run, computed from the
scenario checks, only for the reporter's "Why trials failed" and "Worst value per check"
tables. Those tables are gone from every reporter format (capability-report #229, #230,
#231 and #233), and the grade comes from the declared trial decisions alone.
"""

import json
import shutil

import pytest
from declared_fixture import LINE, ROOT, make_repository, resources

from capability_verifier.run import run

EVIDENCE = ROOT / "tests/fixtures/corner/g1-stock/manifest.json"
DISPLAY_ONLY = ("failure_summary", "worst", "worst_observed")


@pytest.fixture(scope="module")
def fixture_repository(tmp_path_factory):
    return make_repository(tmp_path_factory.mktemp("declared-package"))


@pytest.mark.parametrize("mode", ["PASS", "FAIL"])
def test_bundle_assessment_has_no_failure_summary_or_worst(
    mode, fixture_repository, tmp_path, monkeypatch
):
    monkeypatch.setenv("SOURCE_COMMIT", "a" * 40)
    monkeypatch.setenv("LIVINGPROOF_VERIFIER_VERSION", "dev")
    # The corner fixture's lock predates the specs repository field the bundle requires.
    shutil.copytree(EVIDENCE.parent, tmp_path / "evidence")
    evidence = tmp_path / "evidence/manifest.json"
    manifest = json.loads(evidence.read_text())
    manifest["lock"]["content"]["releases"]["specs"]["repository"] = "Example/specs"
    evidence.write_text(json.dumps(manifest))
    repo, commit = fixture_repository
    out = tmp_path / "out"
    result = run(
        evidence, LINE, out, phase="trial", report_bundle=True, **resources(repo, commit, mode)
    )
    bundle = json.loads((out / "bundle/manifest.json").read_text())
    assessment = bundle["assessment"]
    for field in DISPLAY_ONLY:
        assert field not in assessment, field
        for record in assessment["runs"]:
            assert field not in record, field
    # The grade still comes from the declared trial decisions alone.
    (record,) = assessment["runs"]
    assert record["grade"] == result["grade"] == mode
    assert {d["status"] for d in assessment["decisions"]} == {mode}
    assert len(assessment["decisions"]) == len(bundle["results"])
