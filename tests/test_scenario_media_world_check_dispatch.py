# SPDX-License-Identifier: Apache-2.0
"""The no-pin wrapper media world-document dispatch is gone (#292).

World-graded evidence uses the declared loader. Wrapper mode is refused.
A lock pin alone does not start the media job, so the exit-10/11 world
check and the NO-MEDIA-RESULTS note are no longer in the workflow.
"""

from __future__ import annotations

from test_scenario_loader import _run_step, _script

ROOT_WORKFLOW = "scenario-media"


def test_wrapper_media_mode_is_refused(tmp_path):
    script = _script(ROOT_WORKFLOW, "Scenario evaluator on the recordings")
    done, log = _run_step(
        script,
        "wrapper",
        tmp_path / "media",
        evaluator_commit="",
        manifest='{"plan": {"scenario": "walk-corner@0.1.0"}}\n',
    )
    text = (done.stderr or "") + (done.stdout or "")
    assert done.returncode != 0, text or log
    assert "expected declared or skip" in text
    assert "could not tell whether the evidence has a world document" not in text
    assert not list((tmp_path / "media" / "evaluator-results").rglob("NO-MEDIA-RESULTS.txt"))


def test_workflow_has_no_world_document_exit_dispatch():
    from pathlib import Path

    text = (Path(__file__).parents[1] / ".github" / "workflows" / "scenario.yml").read_text()
    assert "could not tell whether the evidence has a world document" not in text
    assert "needs evaluator-commit" not in text
    assert "NO-MEDIA-RESULTS.txt" not in text
