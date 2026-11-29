# SPDX-License-Identifier: Apache-2.0
"""The report job runs ``collect.py`` from a checkout, not from a copy in the workflow.

``scenario.yml`` used to carry a heredoc of ``src/capability_verifier/collect.py``, so every
collector change was also a workflow edit, and a workflow edit needs the ``workflows``
permission. The report job now checks out the workflow's own repository at the workflow's
own commit and runs the file from there. A collector-only change touches no workflow file.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).parents[1]
WORKFLOW_PATH = ROOT / ".github/workflows/scenario.yml"
WORKFLOW = WORKFLOW_PATH.read_text(encoding="utf-8")
COLLECT_PATH = ROOT / "src/capability_verifier/collect.py"
CHECKOUT_DIR = "workflow-src"
COLLECTOR = f"{CHECKOUT_DIR}/src/capability_verifier/collect.py"
REPORT = yaml.safe_load(WORKFLOW)["jobs"]["report"]["steps"]
APPEND = "Append each evaluator's result documents"
RENDER = "Validate, then render"


def _step(name: str) -> dict:
    (found,) = [step for step in REPORT if step.get("name", "").startswith(name)]
    return found


def _index(name: str) -> int:
    return REPORT.index(_step(name))


def test_the_report_job_checks_out_the_workflow_source_before_it_collects():
    checkouts = [
        (position, step)
        for position, step in enumerate(REPORT)
        if str(step.get("uses", "")).startswith("actions/checkout@")
    ]
    assert len(checkouts) == 1, "the report job needs exactly one checkout, of the workflow source"
    position, step = checkouts[0]
    assert step["with"] == {
        "repository": "${{ job.workflow_repository }}",
        "ref": "${{ job.workflow_sha }}",
        "path": CHECKOUT_DIR,
        "persist-credentials": False,
    }
    assert "if" not in step, "the collector must be there for either render step"
    assert position < _index(APPEND) < _index(RENDER)


def test_both_collector_calls_run_the_checked_out_file():
    calls = []
    for name in (APPEND, RENDER):
        calls += [
            line.strip()
            for line in _step(name)["run"].splitlines()
            if "collect" in line and not line.lstrip().startswith("#")
        ]
    assert calls == [
        f"python3 {COLLECTOR} verified/bundle/manifest.json evaluator-results reports",
        f"python3 {COLLECTOR} --place-integrity reports",
    ]
    assert (ROOT / "src/capability_verifier/collect.py").is_file()
    assert COLLECTOR == f"{CHECKOUT_DIR}/src/capability_verifier/{COLLECT_PATH.name}"


def test_the_workflow_carries_no_copy_of_the_collector():
    assert "COLLECT" not in WORKFLOW  # the heredoc delimiter
    assert "/tmp/collect_evaluator_results.py" not in WORKFLOW
    tree = ast.parse(COLLECT_PATH.read_text(encoding="utf-8"))
    names = [node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]
    assert names, "collect.py defines no function; this check would pass for any workflow"
    pasted = [
        name for name in names if re.search(rf"^\s*def {re.escape(name)}\(", WORKFLOW, re.MULTILINE)
    ]
    assert pasted == []
    # No run of six non-blank collector lines may appear in the workflow either.
    lines = [line.strip() for line in COLLECT_PATH.read_text(encoding="utf-8").splitlines()]
    lines = [line for line in lines if len(line) > 12]
    workflow = [line.strip() for line in WORKFLOW.splitlines()]
    for start in range(len(lines) - 5):
        window = lines[start : start + 6]
        assert not any(workflow[i : i + 6] == window for i in range(len(workflow) - 5)), window


def _job_directory(tmp_path: Path, collector_source: str) -> Path:
    """A report job's workspace: the bundle, one result, and the checkout."""
    work = tmp_path / "job"
    (work / "verified" / "bundle").mkdir(parents=True)
    (work / "verified" / "bundle" / "manifest.json").write_text(
        json.dumps({"results": [{"id": "trial-01"}]}) + "\n", encoding="utf-8"
    )
    results = work / "evaluator-results" / "livingproof-scenario"
    results.mkdir(parents=True)
    (results / "trial-01.json").write_text(
        json.dumps(
            {
                "format": "livingproof-evaluator-result/1.1.0",
                "evaluator": {"id": "livingproof-scenario", "version": "1.2.1"},
                "inputs": [],
                "scenario": {"trial_id": "trial-01", "steps": []},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    target = work / COLLECTOR
    target.parent.mkdir(parents=True)
    target.write_text(collector_source, encoding="utf-8")
    return work


def _run_step(work: Path, name: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run(
        ["bash", "-e", "-c", _step(name)["run"]],
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_the_step_runs_whatever_collect_py_the_checkout_holds(tmp_path):
    """A collector-only change reaches the job without any workflow edit."""
    marker = "COLLECTOR FROM THE CHECKOUT, NOT A COPY"
    work = _job_directory(tmp_path, f"import sys\nprint({marker!r})\nsys.exit(0)\n")
    done = _run_step(work, APPEND)
    assert done.returncode == 0, done.stderr
    assert marker in done.stdout


def test_the_checked_out_collector_appends_the_result_onto_the_bundle(tmp_path):
    work = _job_directory(tmp_path, COLLECT_PATH.read_text(encoding="utf-8"))
    done = _run_step(work, APPEND)
    assert done.returncode == 0, done.stderr
    bundle = json.loads((work / "verified/bundle/manifest.json").read_text(encoding="utf-8"))
    (trial,) = bundle["results"]
    assert trial["evaluator_results"][0]["scenario"]["trial_id"] == "trial-01"


def test_a_missing_checkout_fails_the_step_instead_of_skipping_collection(tmp_path):
    work = _job_directory(tmp_path, "")
    shutil.rmtree(work / CHECKOUT_DIR)
    done = _run_step(work, APPEND)
    assert done.returncode != 0
    assert "collect.py" in done.stderr
