# SPDX-License-Identifier: Apache-2.0
"""The verifier writes no text into any report file (#320).

Run Integrity is an evaluator. What it shows, it declares through the evaluator contract, so
the verifier does not make up trust words and splice them into the rendered reports. The
report job's own steps run with reporter 3.6.0 on a real bundle 1.1.0 export, and every
report file must equal a plain reporter render of the same collected manifest.
"""

from __future__ import annotations

import os
import subprocess

import pytest
from test_collect_integrity import _bundle, _integrity, _write, stored_by_id
from test_report_integrity_not_run_render import _job
from test_walk_hallway_workflow import _checkout_collector, _reporter_3_6_0, _step

from capability_verifier.collect import collect

STATES = {
    "pass": _integrity("example-integrity", ok=True),
    "failed": _integrity("example-integrity", ok=False),
}


@pytest.mark.parametrize("state", STATES)
def test_the_reports_are_the_reporters_render_unchanged(state, tmp_path, monkeypatch):
    job = _job(tmp_path, monkeypatch, integrity=STATES[state], note=None)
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
    reports = job / "reports"
    assert not (reports / "integrity-lines.txt").exists()
    plain = job / "plain"
    plain.mkdir()
    manifest = "verified/bundle/manifest.json"
    for fmt, name in (("markdown", "report.md"), ("html", "report.html")):
        subprocess.run(
            [
                "livingproof-capability-report",
                "render",
                manifest,
                "--format",
                fmt,
                "-o",
                str(plain / name),
            ],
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
    (plain / "report.txt").write_bytes(txt)
    for name in ("report.md", "report.html", "report.txt"):
        assert (reports / name).read_bytes() == (plain / name).read_bytes(), name
    assert "integrity-status" not in (reports / "report.html").read_text(encoding="utf-8")


@pytest.mark.parametrize("ok", [True, False])
def test_collect_writes_no_integrity_lines_file(ok, tmp_path):
    bundle, _ = _bundle(tmp_path)
    downloads = tmp_path / "downloads"
    _write(
        downloads,
        "evaluator-results-example-integrity-playground",
        _integrity("example-integrity", ok=ok),
    )
    report = tmp_path / "report"
    collect(bundle, downloads, report)
    assert "example-integrity" in stored_by_id(bundle)
    assert not (report / "integrity-lines.txt").exists()
