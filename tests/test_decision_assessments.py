# SPDX-License-Identifier: Apache-2.0
"""A graded trial's decision names its assessor types, and each step verdict is an assessment (#428).

The evaluator result says how the evaluator ran (``deterministic`` or ``agentic``) and gives one
verdict and summary per step. The bundle 1.1.0 decision carries ``assessor_types`` and each result
carries one ``assessments`` entry per step. Both used to be written as empty lists. Nothing here
names an evaluator: every value is read from the result document.
"""

import copy
import json
import shutil

import pytest
from declared_fixture import LINE, ROOT, make_repository, resources

from capability_verifier import judgments
from capability_verifier.evaluators import Record, Refusal
from capability_verifier.judgments import aggregate
from capability_verifier.run import run

EVIDENCE = ROOT / "tests/fixtures/corner/g1-stock/manifest.json"
REQUIRED = (
    "id",
    "evaluator",
    "kind",
    "version",
    "status",
    "rationale",
    "mandatory",
    "evidence_ids",
    "provenance",
)


def record(steps, execution="deterministic", version="2.3.4"):
    return Record(
        line="example/check@v1.0.0/evaluator.json",
        repo="example/check",
        ref="v1.0.0",
        commit="a" * 40,
        descriptor_sha256="b" * 64,
        package_name="example-check",
        installed_version="1.0.0",
        exit_code=0,
        outcome="result",
        evaluator_id="check",
        grading="robot",
        document={
            "evaluator": {"id": "check", "version": version, "execution": execution},
            "inputs": [
                {"role": "manifest", "uri": "manifest.json", "sha256": "c" * 64},
                {"role": "observation", "uri": "trial-1.json", "sha256": "d" * 64},
            ],
            "scenario": {"trial_id": "trial-1", "steps": steps},
        },
    )


def step(name, verdict):
    return {"id": name, "verdict": verdict, "summary": f"{name} said {verdict}"}


def run_trial(steps, execution="deterministic", version="2.3.4"):
    result = aggregate(
        {"trial-1": ("trial-1.json", "d" * 64)}, "c" * 64, [record(steps, execution, version)]
    )
    (row,) = result["decisions"]
    return row


@pytest.mark.parametrize(
    "execution,expected", [("deterministic", ["deterministic"]), ("agentic", ["agent"])]
)
def test_assessor_types_come_from_the_evaluator_execution(execution, expected):
    row = run_trial([step("one", "PASS")], execution)
    assert row["assessor_types"] == expected


def test_a_passing_trial_names_its_assessor_type_too():
    assert run_trial([step("one", "PASS")])["assessor_types"] == ["deterministic"]


def test_one_assessment_per_step_with_every_required_key():
    row = run_trial([step("first", "PASS"), step("second", "FAIL")])
    items = row["assessments"]
    assert [item["id"] for item in items] == ["trial-1/first", "trial-1/second"]
    for item in items:
        assert set(REQUIRED) <= set(item)
        assert item["evaluator"] == "check"
        assert item["kind"] == "deterministic"
        assert item["version"] == "2.3.4"
        assert item["mandatory"] is True
        assert item["evidence_ids"] == ["trial-1"]
        assert isinstance(item["provenance"], dict) and item["provenance"]
    assert [item["status"] for item in items] == ["PASS", "FAIL"]
    assert [item["rationale"] for item in items] == ["first said PASS", "second said FAIL"]


@pytest.mark.parametrize(
    "verdict,expected",
    [
        ("PASS", "PASS"),
        ("FAIL", "FAIL"),
        ("INCONCLUSIVE", "INSUFFICIENT_EVIDENCE"),
        ("NOT_EVALUATED", "INSUFFICIENT_EVIDENCE"),
    ],
)
def test_step_verdict_maps_to_assessment_status(verdict, expected):
    row = run_trial([step("one", verdict)])
    assert [item["status"] for item in row["assessments"]] == [expected]


def test_agentic_assessments_are_kind_agent():
    row = run_trial([step("one", "PASS")], "agentic")
    assert [item["kind"] for item in row["assessments"]] == ["agent"]


@pytest.mark.parametrize("mutation", ["no-evaluator", "unknown-execution", "no-summary"])
def test_a_result_that_cannot_be_recorded_refuses(mutation):
    item = record([step("one", "PASS")])
    if mutation == "no-evaluator":
        del item.document["evaluator"]
    elif mutation == "unknown-execution":
        item.document["evaluator"]["execution"] = "other"
    else:
        del item.document["scenario"]["steps"][0]["summary"]
    with pytest.raises(Refusal):
        aggregate({"trial-1": ("trial-1.json", "d" * 64)}, "c" * 64, [item])


def test_does_not_modify_the_result_document():
    item = record([step("one", "FAIL")])
    before = copy.deepcopy(item.document)
    aggregate({"trial-1": ("trial-1.json", "d" * 64)}, "c" * 64, [item])
    assert item.document == before


def test_an_unknown_step_verdict_has_no_status():
    item = record([step("one", "MAYBE")])
    with pytest.raises(Refusal, match="no status"):
        judgments._step_assessments(
            item, item.document, "trial-1", item.document["scenario"]["steps"]
        )


def test_mandatory_follows_the_policy_the_bundle_names(monkeypatch):
    assert (
        run_trial([step("one", "PASS")])["assessments"][0]["mandatory"]
        is judgments._MANDATORY[judgments.POLICY["id"]]
    )
    monkeypatch.setattr(judgments, "POLICY", {"id": "another-policy", "version": "1.0.0"})
    with pytest.raises(Refusal, match="another-policy"):
        run_trial([step("one", "PASS")])


def test_a_prerelease_evaluator_version_gets_the_placeholder_and_keeps_its_own_in_provenance():
    (item,) = run_trial([step("one", "PASS")], version="1.12.1-dev.4")["assessments"]
    assert item["version"] == "0.0.0"
    assert item["provenance"]["evaluator_version"] == "1.12.1-dev.4"
    assert "1.12.1-dev.4" in item["provenance"]["note"]
    assert "0.0.0 is a placeholder" in item["provenance"]["note"]


def test_a_released_evaluator_version_passes_through_unchanged():
    (item,) = run_trial([step("one", "PASS")], version="1.12.0")["assessments"]
    assert item["version"] == "1.12.0"
    assert "evaluator_version" not in item["provenance"]
    assert "note" not in item["provenance"]


@pytest.fixture(scope="module")
def fixture_repository(tmp_path_factory):
    return make_repository(tmp_path_factory.mktemp("declared-package"))


def written_bundle(fixture_repository, tmp_path, monkeypatch, mode, **options):
    monkeypatch.setenv("SOURCE_COMMIT", "a" * 40)
    monkeypatch.setenv("LIVINGPROOF_VERIFIER_VERSION", "dev")
    shutil.copytree(EVIDENCE.parent, tmp_path / "evidence")
    evidence = tmp_path / "evidence/manifest.json"
    manifest = json.loads(evidence.read_text())
    manifest["lock"]["content"]["releases"]["specs"]["repository"] = "Example/specs"
    evidence.write_text(json.dumps(manifest))
    repo, commit = fixture_repository
    out = tmp_path / "out"
    run(
        evidence,
        LINE,
        out,
        phase="trial",
        report_bundle=True,
        **resources(repo, commit, mode, **options),
    )
    return json.loads((out / "bundle/manifest.json").read_text())


@pytest.mark.parametrize(
    "mode,status",
    [("PASS", "PASS"), ("FAIL", "FAIL"), ("INCONCLUSIVE", "INSUFFICIENT_EVIDENCE")],
)
def test_bundle_carries_assessor_types_and_assessments_and_validates(
    mode, status, fixture_repository, tmp_path, monkeypatch
):
    from livingproof_capability_report import core

    bundle = written_bundle(fixture_repository, tmp_path, monkeypatch, mode)
    # The reporter's own validator checks the bundle 1.1.0 schema and that every assessment cites
    # evidence the result declares.
    core.validate_bundle(bundle)
    assert bundle["results"]
    for result in bundle["results"]:
        assert [item["status"] for item in result["assessments"]] == [status]
        for item in result["assessments"]:
            assert set(REQUIRED) <= set(item)
            assert item["evidence_ids"] == [result["id"]]
    decisions = bundle["assessment"]["decisions"]
    assert len(decisions) == len(bundle["results"])
    for decision in decisions:
        assert decision["status"] == status
        assert decision["assessor_types"] == ["deterministic"]
        # failures stay empty until the contract question in #429 is decided.
        assert decision["failures"] == []
    for result in bundle["results"]:
        assert result["original_result"] == {"index": int(result["id"].rsplit("-", 1)[1])}


def test_a_prerelease_evaluator_version_still_validates_as_a_bundle(
    fixture_repository, tmp_path, monkeypatch
):
    from livingproof_capability_report import core

    bundle = written_bundle(
        fixture_repository, tmp_path, monkeypatch, "FAIL", evaluator_version="1.12.1-dev.4"
    )
    core.validate_bundle(bundle)
    for result in bundle["results"]:
        for item in result["assessments"]:
            assert item["version"] == "0.0.0"
            assert item["provenance"]["evaluator_version"] == "1.12.1-dev.4"
