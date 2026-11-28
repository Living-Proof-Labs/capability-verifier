# SPDX-License-Identifier: Apache-2.0
"""The integrity line and the reporter 3.24.0 verdict band use the same trust words.

livingproof-capability-report#164 is done when the hero, the Scenario panel and
the Run Integrity band agree. Reporters 3.6.0 and 3.14.0 (the placement tests)
have no band. 3.24.0, from #171, is the first release that leads the panel with
"This run can be trusted." or "This run can't be trusted.". These tests render
the real corner-left bundle of run 44948999708 with that reporter and this
branch's collector, including singular and plural counts, and they fail if the
three places disagree. The robot's Stored overall status is unchanged, and the
stored result keeps COMPLETED and ERROR.
"""

from __future__ import annotations

import hashlib
import html
import json
import subprocess
import urllib.request
from pathlib import Path

import pytest
from test_report_integrity_pinned_reporter import _render

RELEASE = (
    "https://github.com/Living-Proof-Labs/livingproof-capability-report/releases/download/v3.24.0"
)
WHEELS = {
    "livingproof_common-1.0.0-py3-none-any.whl": (
        "8b7795748b54eeb89610f3716245f45db48ac0474465a5abbf974e7075c1476c"
    ),
    "livingproof_capability_report-3.24.0-py3-none-any.whl": (
        "f6c5721e3366ec1366385f84ca991352f21b40c21d0a31a8dea108f26f7cc6f7"
    ),
}


def _reporter(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("reporter-3-24-0")
    venv = root / "venv"
    subprocess.run(["uv", "venv", "-q", str(venv)], check=True)
    wheels = []
    for name, digest in WHEELS.items():
        target = root / name
        with urllib.request.urlopen(f"{RELEASE}/{name}", timeout=60) as response:
            target.write_bytes(response.read())
        assert hashlib.sha256(target.read_bytes()).hexdigest() == digest, name
        wheels.append(str(target))
    subprocess.run(
        ["uv", "pip", "install", "-q", "--python", str(venv / "bin" / "python"), *wheels],
        check=True,
    )
    return venv / "bin"


@pytest.fixture(scope="module")
def reporter(tmp_path_factory):
    return _reporter(tmp_path_factory)


def _fail_two(document):
    document["integrity"]["run"].update(test_system_status="ERROR", success=False, percentage=0.0)
    for check in document["integrity"]["checks"]:
        if check["id"] in {"completeness", "termination"}:
            check.update(success=False, percentage=0.0)


def _one_check(document, *, fail=False, not_checked=None):
    document["integrity"]["checks"] = [
        check for check in document["integrity"]["checks"] if check["id"] == "completeness"
    ]
    document["integrity"]["checks"][0]["applicable"] = True
    document["integrity"]["checks"][0]["not_checked"] = [
        {"subject": subject} for subject in (not_checked or [])
    ]
    if fail:
        document["integrity"]["run"].update(
            test_system_status="ERROR", success=False, percentage=0.0
        )
        document["integrity"]["checks"][0].update(success=False, percentage=0.0)
    else:
        document["integrity"]["checks"][0].update(success=True, percentage=100.0)


def _inconclusive(document):
    document["integrity"]["run"]["test_system_status"] = "INCONCLUSIVE"


def _completed_success_false(document):
    document["integrity"]["run"]["success"] = False


# (name, mutator, line, band title, band detail). A missing band title means
# the panel has no verdict band (a status that was not graded).
CASES = {
    "pass": (
        lambda document: None,
        "Run Integrity: can be trusted",
        "This run can be trusted.",
        "All 4 checks passed. 3 items were not checked: specs, verifier, lock-command-speed.",
    ),
    "fail": (
        _fail_two,
        "Run Integrity: can't be trusted",
        "This run can't be trusted.",
        (
            "2 of 4 checks failed. Treat this run as inconclusive. This is about the test system, "
            "not the robot. 3 items were not checked: specs, verifier, lock-command-speed."
        ),
    ),
    "singular-pass": (
        _one_check,
        "Run Integrity: can be trusted",
        "This run can be trusted.",
        "The 1 check passed.",
    ),
    "singular-fail": (
        lambda document: _one_check(document, fail=True),
        "Run Integrity: can't be trusted",
        "This run can't be trusted.",
        (
            "1 of 1 check failed. Treat this run as inconclusive. This is about the test system, "
            "not the robot."
        ),
    ),
    "singular-item": (
        lambda document: _one_check(document, not_checked=["specs"]),
        "Run Integrity: can be trusted",
        "This run can be trusted.",
        "The 1 check passed. 1 item was not checked: specs.",
    ),
    "plural-items": (
        lambda document: _one_check(document, not_checked=["specs", "verifier"]),
        "Run Integrity: can be trusted",
        "This run can be trusted.",
        "The 1 check passed. 2 items were not checked: specs, verifier.",
    ),
    "inconclusive": (
        _inconclusive,
        "Run Integrity: INCONCLUSIVE",
        None,
        None,
    ),
}


def _page(tmp_path, reporter, mutator):
    md, txt, job_dir = _render(tmp_path, reporter, result_json=mutator)
    html_page = (job_dir / "reports" / "report.html").read_text(encoding="utf-8")
    stored = json.loads((job_dir / "reports" / "report.json").read_text(encoding="utf-8"))
    run = stored["source_bundle"]["assessment"]["integrity_results"]["livingproof-run-integrity"][
        "integrity"
    ]["run"]
    return md, txt, html_page, run


def _line_after(lines, token):
    here = next(index for index, line in enumerate(lines) if token in line)
    following = lines[here + 1]
    return following if following else lines[here + 2]


@pytest.mark.parametrize("case", CASES)
def test_the_hero_the_scenario_panel_and_the_band_agree(case, reporter, tmp_path):
    mutator, line, title, detail = CASES[case]
    md, txt, page, run = _page(tmp_path, reporter, mutator)
    assert _line_after(md, "; overall ") == line
    assert _line_after(txt, "; overall ").startswith(line)
    shown = f"<p class='stored-status integrity-status'>{html.escape(line, quote=False)}</p>"
    assert page.count(shown) == 2
    assert page.count("Stored overall status: PASS") == 2
    assert "Run Integrity: PASS" not in page and "Run Integrity: FAILED" not in page
    if title is None:
        assert "<div class='eval-verdict " not in page
        assert "This run can be trusted." not in page
        assert "This run can&#x27;t be trusted." not in page
        assert run["test_system_status"] == "INCONCLUSIVE"
        return
    escaped_title = html.escape(title)
    escaped_detail = html.escape(detail)
    klass = "is-trusted" if "can be trusted" in line and "can't" not in line else "is-untrusted"
    assert f"<div class='eval-verdict {klass}'>" in page
    assert f"<p class='eval-verdict-title'>{escaped_title}</p>" in page
    assert f"<p class='eval-verdict-detail'>{escaped_detail}</p>" in page
    expected_status = "COMPLETED" if "can be trusted" in line and "can't" not in line else "ERROR"
    assert run["test_system_status"] == expected_status


def test_completed_with_success_false_is_the_known_disagreement_with_the_band(reporter, tmp_path):
    """Art's review note: the verifier goes by success, the 3.24.0 band by status.

    COMPLETED with success: false is "can't be trusted" on the line and "This
    run can be trusted." on the band. It should not occur from the reference
    evaluator. This pins both sides so a later change is visible.
    """
    md, txt, page, run = _page(tmp_path, reporter, _completed_success_false)
    line = "Run Integrity: can't be trusted"
    assert _line_after(md, "; overall ") == line
    assert _line_after(txt, "; overall ").startswith(line)
    shown = f"<p class='stored-status integrity-status'>{html.escape(line, quote=False)}</p>"
    assert page.count(shown) == 2
    assert "<div class='eval-verdict is-trusted'>" in page
    assert "<p class='eval-verdict-title'>This run can be trusted.</p>" in page
    assert run["test_system_status"] == "COMPLETED" and run["success"] is False
    assert "Run Integrity: PASS" not in page and "Run Integrity: FAILED" not in page
