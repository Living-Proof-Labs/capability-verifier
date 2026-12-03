# SPDX-License-Identifier: Apache-2.0
"""The locked livingproof-capability-report is v4.0.11 and renders advisory facts.

This is the last step of livingproof-capability-report#140: the verifier lock
picks up the reporter that shows descriptor.facts on a non-integrity card. v4.0.11
is the first release with capability-report PR 259 and PR 262.
"""

from __future__ import annotations

import importlib.metadata
import json
import shutil
import tomllib
from pathlib import Path

from livingproof_capability_report.assessed import report_from_bundle
from livingproof_capability_report.core import load_bundle, render

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(__file__).parent / "fixtures" / "g1-playground-bundle"
REPORTER = "livingproof-capability-report"
TAG = "v4.0.11"
VERSION = "4.0.11"
WHEEL = (
    "https://github.com/Living-Proof-Labs/livingproof-capability-report/releases/"
    f"download/{TAG}/livingproof_capability_report-{VERSION}-py3-none-any.whl"
)
WHEEL_SHA256 = "83f615419e5c73d775aaf230a4ee7e187ec0ebfa2961186ad8134e1be555ddc8"


def _declared_url():
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    found = [
        item
        for item in data["dependency-groups"]["dev"]
        if isinstance(item, str) and item.startswith(f"{REPORTER} @ ")
    ]
    assert len(found) == 1, found
    return found[0].split(" @ ", 1)[1]


def _locked_package():
    data = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    packages = [item for item in data["package"] if item.get("name") == REPORTER]
    assert len(packages) == 1, packages
    return packages[0]


def test_pyproject_lock_and_installed_reporter_are_v4_0_11():
    assert _declared_url() == WHEEL
    package = _locked_package()
    assert package["version"] == VERSION
    assert package["source"]["url"] == WHEEL
    wheels = package["wheels"]
    assert len(wheels) == 1
    assert wheels[0]["url"] == WHEEL
    assert wheels[0]["hash"] == f"sha256:{WHEEL_SHA256}"
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    root = next(item for item in lock["package"] if item["name"] == "livingproof-verifier")
    declared = [
        item for item in root["metadata"]["requires-dev"]["dev"] if item.get("name") == REPORTER
    ]
    assert declared == [{"name": REPORTER, "url": WHEEL}]
    assert importlib.metadata.version(REPORTER) == VERSION


def test_a_non_integrity_facts_row_renders_in_a_report_built_from_a_verifier_bundle(tmp_path):
    dest = tmp_path / "bundle"
    shutil.copytree(BUNDLE, dest)
    manifest = dest / "manifest.json"
    bundle = json.loads(manifest.read_text(encoding="utf-8"))
    bundle["assessment"]["advisory_results"] = {
        "example-observation": {
            "format": "livingproof-evaluator-result/1.3.0",
            "evaluator": {
                "id": "example-observation",
                "version": "0.1.0",
                "kind": "advisory",
                "execution": "deterministic",
                "display_name": "Example observation",
                "publisher": "Example Publisher",
                "icon": (
                    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
                    '<rect width="16" height="16" fill="none"/></svg>'
                ),
            },
            "inputs": [
                {
                    "role": "evidence-manifest",
                    "uri": "evidence/manifest.json",
                    "sha256": "b324aa783208399983b969f28924729519e55fc929525a06619cc015a3753261",
                }
            ],
            "timestamps": {
                "started_at": "2026-11-20T15:00:00Z",
                "completed_at": "2026-11-20T15:00:01Z",
            },
            "descriptor": {
                "title": "Example observation",
                "purpose": "Reports measured values as facts rows. It does not grade the robot.",
                "version": "0.1.0",
                "tier": "observation",
                "facts": [
                    {
                        "state": "failed",
                        "label": "Peak stayed in band",
                        "detail": "Trial 2 went over the recorded limit.",
                    },
                    {
                        "state": "passed",
                        "label": "Sensor was calibrated",
                        "detail": "The meter matched its last check.",
                    },
                    {
                        "state": "not_checked",
                        "label": "Ambient baseline",
                        "detail": "The run did not record a quiet period.",
                    },
                    {
                        "state": "setting",
                        "label": "Window used",
                        "detail": "0.20 s",
                        "default": True,
                    },
                ],
            },
            "advisory": {
                "summary": "The rows below are measured observations. Nothing here is a robot grade.",
                "details": "A fixture evaluator used only to show generic facts rows on a card that is not Run Integrity.",
            },
        }
    }
    manifest.write_text(json.dumps(bundle, indent=2) + "\n", encoding="utf-8")
    page = render(report_from_bundle(load_bundle(manifest)), "html")
    assert "id='evaluator-example-observation'" in page
    assert "Peak stayed in band" in page
    assert "Sensor was calibrated" in page
    assert "Ambient baseline" in page
    assert "Window used" in page
    assert "eval-checklist" in page
    assert "<span class='eval-check-pill'>Default</span>" in page
    assert "is-failed" in page
    assert "is-passed" in page
    assert "is-not-checked" in page
    assert "is-setting" in page
    # Markup in the row text is escaped.
    marked = json.loads(manifest.read_text(encoding="utf-8"))
    marked["assessment"]["advisory_results"]["example-observation"]["descriptor"]["facts"] = [
        {"state": "failed", "label": "<b>Peak</b>", "detail": "<img src=x onerror=1>"}
    ]
    manifest.write_text(json.dumps(marked, indent=2) + "\n", encoding="utf-8")
    escaped = render(report_from_bundle(load_bundle(manifest)), "html")
    assert "&lt;b&gt;Peak&lt;/b&gt;" in escaped
    assert "&lt;img src=x onerror=1&gt;" in escaped
    assert "<b>" not in escaped
    assert "<img" not in escaped


def test_facts_rows_survive_the_cli_validate_json_and_html_round_trip(tmp_path):
    """The CLI path (validate, render to JSON, render that JSON to HTML) keeps the rows."""
    from click.testing import CliRunner
    from livingproof_capability_report.cli import report

    dest = tmp_path / "bundle"
    shutil.copytree(BUNDLE, dest)
    manifest = dest / "manifest.json"
    bundle = json.loads(manifest.read_text(encoding="utf-8"))
    bundle["assessment"]["advisory_results"] = {
        "example-observation": {
            "format": "livingproof-evaluator-result/1.3.0",
            "evaluator": {
                "id": "example-observation",
                "version": "0.1.0",
                "kind": "advisory",
                "execution": "deterministic",
                "display_name": "Example observation",
                "publisher": "Example Publisher",
            },
            "inputs": [
                {
                    "role": "evidence-manifest",
                    "uri": "evidence/manifest.json",
                    "sha256": "b324aa783208399983b969f28924729519e55fc929525a06619cc015a3753261",
                }
            ],
            "timestamps": {
                "started_at": "2026-11-20T15:00:00Z",
                "completed_at": "2026-11-20T15:00:01Z",
            },
            "descriptor": {
                "title": "Example observation",
                "purpose": "Reports measured values as facts rows. It does not grade the robot.",
                "version": "0.1.0",
                "tier": "observation",
                "facts": [
                    {
                        "state": "passed",
                        "label": "<script>alert(1)</script> label",
                        "detail": 'x < y & "q"',
                    },
                    {
                        "state": "setting",
                        "label": "Window used",
                        "detail": "0.20 s",
                        "default": True,
                    },
                ],
            },
            "advisory": {
                "summary": "Measured observations only.",
                "details": "A fixture evaluator for the CLI round trip.",
            },
        }
    }
    manifest.write_text(json.dumps(bundle, indent=2) + "\n", encoding="utf-8")
    runner = CliRunner()
    validated = runner.invoke(report, ["validate", str(manifest)])
    assert validated.exit_code == 0, validated.output
    as_json = tmp_path / "report.json"
    rendered = runner.invoke(
        report, ["render", str(manifest), "--format", "json", "-o", str(as_json)]
    )
    assert rendered.exit_code == 0, rendered.output
    stored = json.loads(as_json.read_text(encoding="utf-8"))
    assert "<script>alert(1)</script> label" in json.dumps(stored, ensure_ascii=False)
    as_html = tmp_path / "report.html"
    rendered = runner.invoke(report, ["render", str(as_json), "-o", str(as_html)])
    assert rendered.exit_code == 0, rendered.output
    page = as_html.read_text(encoding="utf-8")
    assert "id='evaluator-example-observation'" in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt; label" in page
    assert "x &lt; y &amp; &quot;q&quot;" in page
    assert "<script>alert(1)" not in page
    assert "<span class='eval-check-pill'>Default</span>" in page
