# SPDX-License-Identifier: Apache-2.0
"""A declared evaluator with no kind is loaded, run and placed (#313).

The contract has no evaluator kind. What an evaluator is placed as comes from the payload its
result carries. How it runs comes from whether its arguments name ``{result_dir}``, and whether
it must produce a result comes from its ``grading``.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from test_collect_integrity import _bundle, stored_by_id
from test_evaluators import (
    ADVISORY,
    COMMIT,
    LINE,
    _declared_result,
    _descriptor,
    _no_branch,
    _plant,
    _resolve,
    _result,
    _run_advisory,
)

from capability_verifier.evaluators import Refusal, prepare, run_lines

SCENARIO_RESULT = {
    "trial_id": "playground-seed-01",
    "steps": [{"id": "fixture", "verdict": "PASS", "summary": "Fixture result."}],
}


def _scenario_document(evaluator_id: str) -> dict:
    document = _result(_declared_result(), evaluator_id)
    del document["integrity"]
    document["scenario"] = SCENARIO_RESULT
    return document


def _runner(package: str, document: dict, *, directory: bool, code: int = 0):
    def run(command, **kwargs):
        if command[:2] == ["git", "ls-remote"]:
            return _no_branch(command, **kwargs)
        if command[0] == "uv" and command[1] == "pip":
            _plant(Path(command[4]), package, "1.2.3", COMMIT)
        elif command[0] != "uv":
            out = Path(command[command.index("--out") + 1])
            if directory:
                out.mkdir(parents=True, exist_ok=True)
                out = out / "trial.json"
            else:
                out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(document), encoding="utf-8")
        status = 0 if command[0] in {"uv", "git"} else code
        return subprocess.CompletedProcess(command, status, "", "")

    return run


def _run(tmp_path, descriptor: dict, document: dict, *, directory: bool = False):
    bundle, root = _bundle(tmp_path)
    manifest = root / "manifest.json"
    manifest.write_text(json.dumps(bundle), encoding="utf-8")
    records = run_lines(
        LINE + "\n",
        evidence=tmp_path / "evidence.json",
        out=tmp_path / "out",
        bundle=manifest,
        work=tmp_path / "work",
        resolve=_resolve,
        run=_runner(descriptor["package"]["name"], document, directory=directory),
        injected={LINE: json.dumps(descriptor).encode()},
    )
    return records, json.loads(manifest.read_text(encoding="utf-8"))


def _trial_results(bundle: dict) -> list[str]:
    return [
        document["evaluator"]["id"]
        for result in bundle["results"]
        for document in result.get("evaluator_results") or []
        if "scenario" in document
    ]


def test_an_evaluator_with_a_run_payload_is_placed_on_its_run(tmp_path):
    bundle, _root = _bundle(tmp_path / "probe")
    document = _result(_declared_result())
    document["integrity"]["run"]["id"] = bundle["assessment"]["runs"][0]["run_id"]
    descriptor = _descriptor()
    assert "kind" not in descriptor
    records, stored = _run(tmp_path / "run", descriptor, document)
    assert records[0].outcome == "result"
    assert list(stored_by_id(stored)) == ["example-integrity"]
    assert "advisory_results" not in stored["assessment"]


def test_an_evaluator_with_an_advisory_payload_is_stored_as_advisory(tmp_path):
    bundle, root = _bundle(tmp_path)
    manifest = root / "manifest.json"
    manifest.write_text(json.dumps(bundle), encoding="utf-8")
    descriptor = json.loads((ADVISORY / "implementation.json").read_text(encoding="utf-8"))
    assert "kind" not in descriptor
    records = _run_advisory(
        tmp_path, 0, "", (ADVISORY / "result.json").read_bytes(), bundle=manifest
    )
    stored = json.loads(manifest.read_text(encoding="utf-8"))
    assert records[0].outcome == "result"
    assert list(stored["assessment"]["advisory_results"]) == ["battery-thermal"]
    assert stored_by_id(stored) == {}


def test_a_grading_evaluator_that_writes_a_directory_is_run_and_placed(tmp_path):
    descriptor = _descriptor(
        id="example-grader",
        grading="robot",
        package={"name": "example-grader"},
        arguments=["{evidence_manifest}", "--out", "{result_dir}"],
    )
    records, stored = _run(
        tmp_path, descriptor, _scenario_document("example-grader"), directory=True
    )
    assert records[0].outcome == "result"
    assert records[0].writes_result_dir is True
    assert _trial_results(stored) == ["example-grader"]
    assert list(stored["assessment"]["scenario_provenance"]) == ["example-grader"]


def test_a_grading_evaluator_that_writes_one_file_is_run_and_placed(tmp_path):
    descriptor = _descriptor(
        id="example-grader", grading="robot", package={"name": "example-grader"}
    )
    records, stored = _run(tmp_path, descriptor, _scenario_document("example-grader"))
    assert records[0].outcome == "result"
    assert records[0].writes_result_dir is False
    assert _trial_results(stored) == ["example-grader"]
    assert list(stored["assessment"]["scenario_provenance"]) == ["example-grader"]


def test_a_grading_evaluator_with_no_result_refuses_the_run(tmp_path):
    descriptor = _descriptor(
        id="example-grader", grading="robot", package={"name": "example-grader"}
    )
    bundle, root = _bundle(tmp_path)
    manifest = root / "manifest.json"
    manifest.write_text(json.dumps(bundle), encoding="utf-8")
    before = manifest.read_bytes()
    with pytest.raises(Refusal, match="declared evaluator example-grader: failure"):
        run_lines(
            LINE + "\n",
            evidence=tmp_path / "evidence.json",
            out=tmp_path / "out",
            bundle=manifest,
            work=tmp_path / "work",
            resolve=_resolve,
            run=_runner("example-grader", {}, directory=False, code=3),
            injected={LINE: json.dumps(descriptor).encode()},
        )
    assert manifest.read_bytes() == before


def test_a_result_that_still_names_a_kind_is_refused(tmp_path):
    document = _result(_declared_result())
    document["evaluator"]["kind"] = "integrity"
    records, _stored = _run(tmp_path, _descriptor(), document)
    assert records[0].outcome == "failure"
    assert "evaluator-result schema" in records[0].note


def test_a_descriptor_that_still_names_a_kind_is_refused():
    with pytest.raises(Refusal, match="implementation schema"):
        prepare(
            LINE + "\n",
            resolve=_resolve,
            run=_no_branch,
            injected={LINE: json.dumps(_descriptor(kind="integrity")).encode()},
        )


def _directory_descriptor(**overrides) -> dict:
    return _descriptor(
        id="example-writer",
        package={"name": "example-writer"},
        arguments=["{evidence_manifest}", "--out", "{result_dir}"],
        **overrides,
    )


@pytest.mark.parametrize("directory", [False, True], ids=["result-file", "result-dir"])
def test_a_scenario_payload_from_an_evaluator_that_does_not_grade_is_not_placed(
    tmp_path, directory
):
    descriptor = _directory_descriptor() if directory else _descriptor(id="example-writer")
    descriptor["package"] = {"name": "example-writer"}
    assert descriptor["grading"] == "none"
    document = _scenario_document("example-writer")
    document["scenario"]["steps"][0]["verdict"] = "FAIL"
    if directory:
        with pytest.raises(Refusal, match="declared evaluator example-writer: failure"):
            _run(tmp_path, descriptor, document, directory=True)
        return
    records, stored = _run(tmp_path, descriptor, document)
    assert records[0].outcome == "failure"
    assert "does not grade the robot" in records[0].note
    assert _trial_results(stored) == []
    assert "scenario_provenance" not in stored["assessment"]
    assert list(stored["assessment"]["advisory_not_run"]) == ["example-writer"]


def test_a_grading_evaluator_whose_result_has_no_scenario_payload_refuses_the_run(tmp_path):
    descriptor = _descriptor(
        id="example-grader", grading="robot", package={"name": "example-grader"}
    )
    document = _result(_declared_result(), "example-grader")
    assert "integrity" in document and "scenario" not in document
    with pytest.raises(Refusal, match="declared evaluator example-grader: failure.*scenario"):
        _run(tmp_path, descriptor, document)


def test_a_result_dir_writer_that_does_not_grade_and_writes_no_result_refuses_the_run(tmp_path):
    descriptor = _directory_descriptor()
    assert descriptor["grading"] == "none"
    bundle, root = _bundle(tmp_path)
    manifest = root / "manifest.json"
    manifest.write_text(json.dumps(bundle), encoding="utf-8")
    before = manifest.read_bytes()
    with pytest.raises(Refusal, match="declared evaluator example-writer: failure"):
        run_lines(
            LINE + "\n",
            evidence=tmp_path / "evidence.json",
            out=tmp_path / "out",
            bundle=manifest,
            work=tmp_path / "work",
            resolve=_resolve,
            run=_runner("example-writer", {}, directory=True, code=3),
            injected={LINE: json.dumps(descriptor).encode()},
        )
    assert manifest.read_bytes() == before
