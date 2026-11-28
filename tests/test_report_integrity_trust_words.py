# SPDX-License-Identifier: Apache-2.0
"""The integrity line uses the same words as the reporter's verdict band.

Living-Proof-Labs/livingproof-capability-report#164: the run page said one answer three
ways, ``Run Integrity: PASS`` in the hero and the Scenario panel, and ``Status: COMPLETED``
in the Run Integrity panel. The panel now says "This run can be trusted." or "This run
can't be trusted." (capability-report#163), so the line placed next to the verdict says
``Run Integrity: can be trusted`` or ``Run Integrity: can't be trusted``. The robot's own
``Stored overall status`` is unchanged, and the stored result keeps COMPLETED and ERROR.
"""

from __future__ import annotations

import copy
import html

import pytest
from test_collect_integrity import _integrity

from capability_verifier.collect import (
    INTEGRITY_FILE,
    integrity_report_lines,
    place_integrity_lines,
)

PAGE = (
    "<main class='wrap'><div class='summary-hero'>"
    "<p class='stored-status'>Stored overall status: FAIL</p></div>"
    "<div class='stored-run'><p class='stored-status'>Stored overall status: FAIL</p></div>"
    "</main>\n"
)


def _bundle(*documents):
    return {
        "assessment": {
            "integrity_results": {doc["evaluator"]["id"]: doc for doc in documents},
        }
    }


@pytest.mark.parametrize(
    ("ok", "line"),
    [(True, "Run Integrity: can be trusted"), (False, "Run Integrity: can't be trusted")],
)
def test_the_line_says_whether_the_run_can_be_trusted(ok, line):
    lines = integrity_report_lines(_bundle(_integrity("livingproof-run-integrity", ok=ok)))
    assert lines == [line]


def test_no_line_says_pass_or_failed_for_a_judged_result():
    for ok in (True, False):
        (line,) = integrity_report_lines(_bundle(_integrity("livingproof-run-integrity", ok=ok)))
        assert "PASS" not in line and "FAILED" not in line
        assert "COMPLETED" not in line and "ERROR" not in line


def test_a_completed_run_that_did_not_succeed_cannot_be_trusted():
    document = _integrity("livingproof-run-integrity", ok=True)
    document["integrity"]["run"]["success"] = False
    assert integrity_report_lines(_bundle(document)) == ["Run Integrity: can't be trusted"]


def test_a_status_that_was_not_graded_is_still_shown_as_it_is():
    document = _integrity("livingproof-run-integrity", ok=True)
    document["integrity"]["run"]["test_system_status"] = "INCONCLUSIVE"
    assert integrity_report_lines(_bundle(document)) == ["Run Integrity: INCONCLUSIVE"]


def test_each_integrity_evaluator_gets_its_own_line_in_the_same_words():
    lines = integrity_report_lines(
        _bundle(
            _integrity("livingproof-run-integrity", ok=True),
            _integrity("example-pins", ok=False, display_name="Pins"),
        )
    )
    assert lines == ["Run Integrity: can be trusted", "Pins: can't be trusted"]


@pytest.mark.parametrize("ok", [True, False])
def test_the_hero_and_the_scenario_panel_both_get_the_same_words(tmp_path, ok):
    lines = integrity_report_lines(_bundle(_integrity("livingproof-run-integrity", ok=ok)))
    (tmp_path / INTEGRITY_FILE).write_text("\n".join(lines) + "\n", encoding="utf-8")
    (tmp_path / "report.html").write_text(copy.copy(PAGE), encoding="utf-8")
    assert place_integrity_lines(tmp_path)
    page = (tmp_path / "report.html").read_text(encoding="utf-8")
    word = "can be trusted" if ok else "can't be trusted"
    shown = f"<p class='stored-status integrity-status'>Run Integrity: {html.escape(word, quote=False)}</p>"
    assert page.count(shown) == 2
    assert page.count("Stored overall status: FAIL") == 2
    assert "Run Integrity: PASS" not in page and "Run Integrity: FAILED" not in page
