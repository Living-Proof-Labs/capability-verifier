# SPDX-License-Identifier: Apache-2.0
"""An unsupported run finishes scenario-media the way it finishes scenario-evaluator (#307).

PR 308's end-to-end run found that a world-graded run with ``scenario_supported`` unmet
and no trials failed scenario-media: the locked verifier's tools/run_scenario_media.py
handed the empty run to the evaluator, which raised "media.json lists no trials".
scenario-evaluator writes ``UNSUPPORTED.txt`` and exits 0 for the same run. The guard is
a stdlib-only step in this workflow, before any tool runs, so it works with any locked
verifier: it writes the same note under livingproof-scenario-media and the later steps
are skipped.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[1]
WORKFLOW = ROOT / ".github/workflows/scenario.yml"
FIXTURES = ROOT / "tests/fixtures"
NOTE = "no trial: precondition scenario_supported unmet"
SKIPPED = "steps.unsupported.outputs.unsupported != 'true'"


def _steps():
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["scenario-media"]["steps"]


def _guard():
    steps = [s for s in _steps() if s.get("id") == "unsupported"]
    assert len(steps) == 1
    return steps[0]


def _script():
    run = _guard()["run"]
    match = re.search(r"python3 - <<'PY'\n(.*?)\nPY\b", run, flags=re.DOTALL)
    assert match, run
    return match.group(1)


def _run(tmp_path, manifest):
    (tmp_path / "evidence").mkdir()
    if manifest is not None:
        text = manifest if isinstance(manifest, str) else json.dumps(manifest)
        (tmp_path / "evidence/manifest.json").write_text(text, encoding="utf-8")
    output = tmp_path / "github-output"
    env = {"PATH": os.environ["PATH"], "GITHUB_OUTPUT": str(output)}
    done = subprocess.run(
        [sys.executable, "-c", _script()],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    written = output.read_text(encoding="utf-8") if output.exists() else ""
    return done, written


def _fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_the_guard_runs_before_any_tool_and_the_tools_are_skipped():
    steps = _steps()
    names = [s.get("id") or s.get("name") or s.get("uses") for s in steps]
    index = names.index("unsupported")
    evidence = next(
        i
        for i, s in enumerate(steps)
        if s.get("with", {}).get("path") == "evidence" and "download-artifact" in s.get("uses", "")
    )
    assert evidence < index
    for step in steps[index + 1 :]:
        if "upload-artifact" in step.get("uses", ""):
            assert step["if"] == "always()"
            continue
        if str(step.get("uses", "")).startswith("actions/checkout@"):
            continue  # a checkout runs no tool; its gate is the trial job's
        assert SKIPPED in step.get("if", ""), step.get("name") or step.get("uses")
    guard = _guard()
    assert "uv " not in guard["run"]
    assert "PYTHONPATH" not in guard["run"]
    assert "capability_verifier" not in _script()
    assert "if" not in guard


def test_an_unsupported_run_writes_the_scenario_evaluator_note_and_exits_0(tmp_path):
    done, output = _run(tmp_path, _fixture("corner/unsupported/manifest.json"))
    assert done.returncode == 0, done.stderr
    assert "unsupported=true" in output.splitlines()
    note = tmp_path / "evaluator-results/livingproof-scenario-media/UNSUPPORTED.txt"
    assert note.read_text(encoding="utf-8") == NOTE + "\n"
    tool = (ROOT / "src/capability_verifier/evaluators.py").read_text(encoding="utf-8")
    assert NOTE in tool


def test_the_real_sim_mujoco_unsupported_manifest_is_guarded(tmp_path):
    done, output = _run(tmp_path, _fixture("sim-mujoco-55-unsupported.json"))
    assert done.returncode == 0, done.stderr
    assert "unsupported=true" in output.splitlines()


@pytest.mark.parametrize(
    "fixture", ["corner/g1-stock/manifest.json", "hallway/evidence-2.0.0/manifest.json"]
)
def test_a_supported_run_is_left_to_the_tools(tmp_path, fixture):
    done, output = _run(tmp_path, _fixture(fixture))
    assert done.returncode == 0, done.stderr
    assert "unsupported=false" in output.splitlines()
    assert not (tmp_path / "evaluator-results").exists()


def test_unmet_with_trials_or_not_required_is_left_to_the_tools(tmp_path):
    base = _fixture("corner/unsupported/manifest.json")
    with_trials = json.loads(json.dumps(base))
    with_trials["trials"]["results"] = [{"seed": 1}]
    done, output = _run(tmp_path, with_trials)
    assert done.returncode == 0 and "unsupported=false" in output.splitlines()
    optional = json.loads(json.dumps(base))
    optional["preconditions"][0]["required"] = False
    other = tmp_path / "other"
    other.mkdir()
    done, output = _run(other, optional)
    assert done.returncode == 0 and "unsupported=false" in output.splitlines()


@pytest.mark.parametrize("manifest", [None, "not json", "[]"])
def test_an_unreadable_manifest_fails_the_job(tmp_path, manifest):
    done, output = _run(tmp_path, manifest)
    assert done.returncode != 0
    assert "unsupported=" not in output


def test_the_end_to_end_case_expects_the_media_note():
    expected = json.loads(
        (ROOT / ".github/scenario-e2e/expected.json").read_text(encoding="utf-8")
    )["cases"]["g1-unsupported-walk-corner-left"]
    assert expected["evaluator-results-livingproof-scenario-media-stock"] == {
        "livingproof-scenario-media/UNSUPPORTED.txt": NOTE
    }
    trial = expected["evaluator-results-livingproof-scenario-stock"]
    assert trial["livingproof-scenario/UNSUPPORTED.txt"] == NOTE
    assert trial["livingproof-scenario/note.txt"] == NOTE
    assert trial["evaluators-provenance.json"] == "file"
