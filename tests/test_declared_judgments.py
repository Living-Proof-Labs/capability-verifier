# SPDX-License-Identifier: Apache-2.0
import copy

import pytest

from capability_verifier.evaluators import Record, Refusal
from capability_verifier.judgments import aggregate


def record(verdict="PASS", grading="robot"):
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
        grading=grading,
        document={
            "evaluator": {"id": "check", "version": "1.0.0", "execution": "deterministic"},
            "inputs": [
                {"role": "manifest", "uri": "manifest.json", "sha256": "c" * 64},
                {"role": "observation", "uri": "trial-1.json", "sha256": "d" * 64},
            ],
            "scenario": {
                "trial_id": "trial-1",
                "steps": [{"id": "check", "verdict": verdict, "summary": "a step"}],
            },
        },
    )


def run(records):
    return aggregate({"trial-1": ("trial-1.json", "d" * 64)}, "c" * 64, records)


def test_empty_declaration_has_no_grade():
    assert "grade" not in run([])


def test_non_grading_result_does_not_grade():
    assert "grade" not in run([record("FAIL", grading="none")])


@pytest.mark.parametrize(
    "verdict,expected",
    [
        ("PASS", "PASS"),
        ("FAIL", "FAIL"),
        ("NOT_EVALUATED", "INSUFFICIENT_EVIDENCE"),
        ("INCONCLUSIVE", "INSUFFICIENT_EVIDENCE"),
    ],
)
def test_only_declared_verdicts_contribute(verdict, expected):
    assert run([record(verdict)])["grade"] == expected


@pytest.mark.parametrize("outcome", ["failure", "refused", "skipped"])
def test_missing_declared_result_is_operational_refusal(outcome):
    item = record()
    item.outcome = outcome
    with pytest.raises(Refusal, match="no usable result"):
        run([item])


def test_omitted_expected_trial_refuses():
    with pytest.raises(Refusal, match="omitted"):
        aggregate(
            {"trial-1": ("trial-1.json", "d" * 64), "trial-2": ("trial-2.json", "e" * 64)},
            "c" * 64,
            [record()],
        )


@pytest.mark.parametrize(
    "mutation", ["manifest", "observation", "wrong-trial", "no-steps", "duplicate", "unknown"]
)
def test_unbound_or_malformed_verdict_refuses(mutation):
    item = record()
    if mutation in {"manifest", "observation"}:
        for entry in item.document["inputs"]:
            if entry["role"] == mutation:
                entry["sha256"] = "e" * 64
    elif mutation == "wrong-trial":
        item.document["scenario"]["trial_id"] = "another-trial"
    elif mutation == "no-steps":
        item.document["scenario"]["steps"] = []
    elif mutation == "duplicate":
        item.document["scenario"]["steps"] *= 2
    else:
        item.document["scenario"]["steps"][0]["verdict"] = "MAYBE"
    with pytest.raises(Refusal):
        run([item])


def test_does_not_modify_evaluator_result():
    item = record()
    before = copy.deepcopy(item.document)
    run([item])
    assert item.document == before


def test_repeated_trial_claim_refuses():
    item = record()
    item.documents = [item.document, copy.deepcopy(item.document)]
    with pytest.raises(Refusal, match="twice"):
        run([item])


def test_no_declarations_require_no_network(monkeypatch):
    from capability_verifier import evaluators

    def forbidden(*args, **kwargs):
        raise AssertionError("empty declaration contacted a remote service")

    monkeypatch.setattr(evaluators, "fetch_bytes", forbidden)
    monkeypatch.setattr(evaluators.evaluator_schemas, "load", forbidden)
    assert evaluators.prepare("") == []


def test_missing_resource_refuses_before_install(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from capability_verifier import evaluators

    descriptor = {
        "id": "declared-check",
        "arguments": ["{evidence_manifest}", "{thresholds}", "{result_dir}"],
        "entrypoint": {"module": "declared_check"},
    }
    prepared = SimpleNamespace(
        document=descriptor,
        declaration=SimpleNamespace(repository="example/check"),
        commit="a" * 40,
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("installed before validating declared resources")

    monkeypatch.setattr(evaluators, "install", forbidden)
    with pytest.raises(Refusal, match="thresholds"):
        evaluators._execute_scenario(
            prepared,
            evidence=tmp_path / "manifest.json",
            media_dir=None,
            out=tmp_path / "out",
            work=tmp_path / "work",
            timeout=1,
            run=forbidden,
            phase="trial",
        )
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize(
    "reference", ["trial-1.json", "./trial-2.json", "file:///trial-2.json", "../trial-2.json"]
)
def test_same_bytes_do_not_authorize_another_trial_reference(reference):
    item = record()
    other = copy.deepcopy(item.document)
    other["scenario"]["trial_id"] = "trial-2"
    other["inputs"][1]["uri"] = reference
    item.documents = [item.document, other]
    with pytest.raises(Refusal, match="observation"):
        aggregate(
            {"trial-1": ("trial-1.json", "d" * 64), "trial-2": ("trial-2.json", "d" * 64)},
            "c" * 64,
            [item],
        )


def test_distinct_references_with_identical_bytes_are_valid_when_exact():
    item = record()
    other = copy.deepcopy(item.document)
    other["scenario"]["trial_id"] = "trial-2"
    other["inputs"][1]["uri"] = "trial-2.json"
    item.documents = [item.document, other]
    assert (
        aggregate(
            {"trial-1": ("trial-1.json", "d" * 64), "trial-2": ("trial-2.json", "d" * 64)},
            "c" * 64,
            [item],
        )["grade"]
        == "PASS"
    )
