# SPDX-License-Identifier: Apache-2.0
"""A run marks an evaluator required, and a required evaluator with no result refuses (#313).

The marker is the word ``required`` before a declaration line. Nothing is required unless a line
says so. A required evaluator that writes no result refuses the run, the way an integrity
evaluator did under the 1.x contract. One that is not required is recorded as not run.
"""

from __future__ import annotations

import json

import pytest
from test_collect_integrity import _bundle
from test_evaluators import LINE, _declared_result, _descriptor, _resolve, _result
from test_no_evaluator_kind import _runner

from capability_verifier.evaluators import Refusal, parse_lines, run_lines


def _run(tmp_path, *, required: bool, code: int, descriptor: dict | None = None):
    descriptor = _descriptor() if descriptor is None else descriptor
    bundle, root = _bundle(tmp_path)
    document = _result(_declared_result())
    document["integrity"]["run"]["id"] = bundle["assessment"]["runs"][0]["run_id"]
    manifest = root / "manifest.json"
    manifest.write_text(json.dumps(bundle), encoding="utf-8")
    before = manifest.read_bytes()
    text = ("required " if required else "") + LINE + "\n"
    try:
        records = run_lines(
            text,
            evidence=tmp_path / "evidence.json",
            out=tmp_path / "out",
            bundle=manifest,
            work=tmp_path / "work",
            resolve=_resolve,
            run=_runner(descriptor["package"]["name"], document, directory=False, code=code),
            injected={LINE: json.dumps(descriptor).encode()},
        )
    except Refusal:
        assert manifest.read_bytes() == before
        raise
    return records, json.loads(manifest.read_text(encoding="utf-8"))


def test_nothing_is_required_unless_a_line_says_so():
    (plain,) = parse_lines(LINE + "\n")
    (marked,) = parse_lines("required " + LINE + "\n")
    assert plain.required is False
    assert marked.required is True
    assert marked.line == plain.line == LINE


@pytest.mark.parametrize(
    "text",
    [
        "required",
        "required\n",
        f"requiredx {LINE}",
        f"required: {LINE}",
        f"Required {LINE}",
        f"REQUIRED {LINE}",
    ],
)
def test_a_marker_without_a_declaration_line_is_refused(text):
    with pytest.raises(Refusal, match="declaration line"):
        parse_lines(text)


def test_the_marker_needs_whitespace_after_it():
    # "required" glued to the owner is an owner named requiredacme, not a marked line.
    (declaration,) = parse_lines(f"required{LINE}\n")
    assert declaration.required is False
    assert declaration.line == f"required{LINE}"


@pytest.mark.parametrize("code", [2, 3], ids=["refused", "unlisted-exit-code"])
def test_a_required_evaluator_with_no_result_refuses_the_run(tmp_path, code):
    with pytest.raises(Refusal, match="declared evaluator example-integrity"):
        _run(tmp_path, required=True, code=code)


@pytest.mark.parametrize("code", [2, 3], ids=["refused", "unlisted-exit-code"])
def test_an_evaluator_that_is_not_required_and_has_no_result_is_recorded_as_not_run(tmp_path, code):
    records, stored = _run(tmp_path, required=False, code=code)
    assert records[0].outcome in {"refused", "failure"}
    assert list(stored["assessment"]["advisory_not_run"]) == ["example-integrity"]


def test_a_required_evaluator_that_writes_a_result_is_placed(tmp_path):
    records, stored = _run(tmp_path, required=True, code=0)
    assert records[0].outcome == "result"
    assert "advisory_not_run" not in stored["assessment"]


def test_an_evaluator_that_grades_the_robot_refuses_without_being_marked_required(tmp_path):
    descriptor = _descriptor(
        id="example-grader", grading="robot", package={"name": "example-grader"}
    )
    with pytest.raises(Refusal, match="declared evaluator example-grader"):
        _run(tmp_path, required=False, code=2, descriptor=descriptor)
