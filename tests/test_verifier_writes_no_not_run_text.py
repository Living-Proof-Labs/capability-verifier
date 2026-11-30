# SPDX-License-Identifier: Apache-2.0
"""A recorded missing integrity result puts no verifier text into the reports (#320).

The loader stores ``assessment.integrity_not_run`` when a declared integrity evaluator
fails or is refused. Before #320 the collector turned that record into a
``Run Integrity: NOT RUN`` or ``Run Integrity: REFUSED`` line and the report job placed it
in every report file. The report job's own steps run with reporter 3.6.0 on a real bundle
1.1.0 export that already carries the record, and every report file must equal a plain
reporter render of the same collected manifest.
"""

from __future__ import annotations

import json
import os
import subprocess

import pytest
from test_collect_integrity import _bundle
from test_report_integrity_not_run_render import _job
from test_walk_hallway_workflow import _checkout_collector, _reporter_3_6_0, _step

from capability_verifier.collect import _attach_not_run, collect

RECORDS = {
    "not-run": {"job_result": "failure", "reason": "the evaluator exited 1", "refused": False},
    "refused": {"job_result": "failure", "reason": "refused the run", "refused": True},
}


def _render(job, env, out):
    out.mkdir()
    manifest = "verified/bundle/manifest.json"
    for fmt, name in (("markdown", "report.md"), ("html", "report.html")):
        subprocess.run(
            ["livingproof-capability-report", "render", manifest, "--format", fmt, "-o"]
            + [str(out / name)],
            cwd=job,
            env=env,
            check=True,
        )
    txt = subprocess.run(
        ["livingproof-capability-report", "render", "reports/report.json"],
        cwd=job,
        env=env,
        check=True,
        capture_output=True,
    ).stdout
    (out / "report.txt").write_bytes(txt)


@pytest.mark.parametrize("record", RECORDS)
def test_a_not_run_record_leaves_the_reporters_render_unchanged(record, tmp_path, monkeypatch):
    job = _job(tmp_path, monkeypatch, integrity=None, note=None)
    path = job / "verified" / "bundle" / "manifest.json"
    bundle = json.loads(path.read_text(encoding="utf-8"))
    _attach_not_run(bundle, **RECORDS[record], evaluator="example-integrity")
    path.write_text(json.dumps(bundle, indent=2) + "\n", encoding="utf-8")
    env = dict(os.environ)
    env["PATH"] = f"{_reporter_3_6_0(tmp_path)}{os.pathsep}{env['PATH']}"
    env["EVALUATOR_RESULTS_PATTERN"] = "evaluator-results-*-playground"
    for name in ("Append each evaluator's result documents", "Validate, then render"):
        subprocess.run(
            ["bash", "-e", "-c", _checkout_collector(_step(name), job)],
            cwd=job,
            env=env,
            check=True,
        )
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["assessment"]["integrity_not_run"]["evaluator"] == "example-integrity"
    reports = job / "reports"
    assert not (reports / "integrity-lines.txt").exists()
    _render(job, env, job / "plain")
    for name in ("report.md", "report.html", "report.txt"):
        text = (reports / name).read_bytes()
        assert text == (job / "plain" / name).read_bytes(), name
        assert b"Run Integrity: NOT RUN" not in text, name
        assert b"Run Integrity: REFUSED" not in text, name


@pytest.mark.parametrize("record", RECORDS)
def test_collect_writes_no_integrity_lines_for_a_not_run_record(record, tmp_path):
    bundle, _ = _bundle(tmp_path)
    _attach_not_run(bundle, **RECORDS[record], evaluator="example-integrity")
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    report = tmp_path / "report"
    collect(bundle, downloads, report)
    assert bundle["assessment"]["integrity_not_run"]["evaluator"] == "example-integrity"
    assert not (report / "integrity-lines.txt").exists()
