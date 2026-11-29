# SPDX-License-Identifier: Apache-2.0
"""Breaking-release checks for cv#292 step two (Vera's review of PR 306).

- A 0.2.0 lock may omit the Scenario pin, and then nothing is checked out for it.
- An older lock that still names the pin is checked against the locked verifier,
  and a mismatched tag or commit still fails.
- A lock pin against a verifier that no longer requests the package at runtime
  fails closed (the relock must drop the pin).
- The pin alone starts no Scenario job and writes no card.

The strict xfails below are open findings on PR 306. When one is fixed, its xfail
turns into a failure: remove the marker so it becomes a normal test.
"""

from __future__ import annotations

import ast
import copy
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from test_evaluators import COMMIT, _no_branch, _plant, _resolve, _schema_fetch
from test_lock_format_docs import _minimal_v2, _read_error

from capability_verifier import definition as d
from capability_verifier import evaluator_pin
from capability_verifier.evaluators import Refusal, route_lines, run_lines

ROOT = Path(__file__).parents[1]
SCENARIO = yaml.safe_load((ROOT / ".github" / "workflows" / "scenario.yml").read_text())
REPO = "Living-Proof-Labs/livingproof-evaluator-scenario"
OLD_TAG = "v1.5.3"
OLD_COMMIT = "ca9d337a771269d07feec94c99f199bef7fca808"
NO_ROOTS = ROOT / "tests" / "fixtures" / "evaluators" / "scenario.json"
CORNER = ROOT / "tests" / "fixtures" / "corner" / "g1-stock" / "manifest.json"
UNSUPPORTED_CORNER = ROOT / "tests" / "fixtures" / "sim-mujoco-55-unsupported.json"
LINE = "acme/widgets@v1.2.3/scenario.json"
RUN_INTEGRITY = "acme/integrity@v1.2.3/run-integrity.json"
INTEGRITY = ROOT / "tests" / "fixtures" / "evaluators" / "run-integrity.json"


def _old_verifier(dest: Path) -> None:
    """A verifier checkout as v4.x shipped it: runtime request plus uv.lock source."""
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "pyproject.toml").write_text(
        "[project]\nname = 'capability-verifier'\nversion = '0.0.0'\ndependencies = [\n"
        f'    "livingproof-evaluator-scenario @ git+https://github.com/{REPO}.git@{OLD_TAG}",\n'
        "]\n"
    )
    (dest / "uv.lock").write_text(
        "version = 1\n\n[[package]]\nname = 'livingproof-evaluator-scenario'\n"
        "version = '1.5.3'\n"
        f'source = {{ git = "https://github.com/{REPO}.git?rev={OLD_TAG}#{OLD_COMMIT}" }}\n'
    )


def _this_verifier(dest: Path) -> None:
    """This checkout: the package is only in the dev group."""
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "pyproject.toml", dest / "pyproject.toml")
    shutil.copy(ROOT / "uv.lock", dest / "uv.lock")


def _lock_with_pin(tag=OLD_TAG, commit=OLD_COMMIT) -> dict:
    lock = _minimal_v2()
    lock["evaluators"] = {
        "livingproof-evaluator-scenario": {"repository": REPO, "tag": tag, "commit": commit}
    }
    return lock


def _install(monkeypatch, plant, lock, tmp_path):
    calls = []

    def fake_checkout(repository, ref, dest):
        calls.append((repository, ref))
        plant(Path(dest))
        return ref

    monkeypatch.setattr(d, "checkout", fake_checkout)
    monkeypatch.setattr(evaluator_pin, "resolve_evaluator_tag", lambda repo, tag: OLD_COMMIT)
    return d.evaluator_install_problems(lock, tmp_path / "verifier"), calls


def test_a_0_2_0_lock_without_the_scenario_pin_reads_and_checks_nothing(tmp_path, monkeypatch):
    lock = _minimal_v2()
    lock["evaluators"] = {}
    assert _read_error(lock, tmp_path) is None
    problems, calls = _install(monkeypatch, _old_verifier, lock, tmp_path)
    assert problems == []
    assert calls == [], "no verifier checkout is needed when the lock has no Scenario pin"


def test_a_0_2_0_lock_still_requires_the_evaluators_key(tmp_path):
    lock = _minimal_v2()
    del lock["evaluators"]
    assert "missing evaluators" in (_read_error(lock, tmp_path) or "")


def test_an_older_lock_with_a_matching_pin_is_checked_and_passes(tmp_path, monkeypatch):
    lock = _lock_with_pin()
    assert _read_error(lock, tmp_path) is None
    problems, calls = _install(monkeypatch, _old_verifier, lock, tmp_path)
    assert problems == []
    assert calls == [(lock["releases"]["verifier"]["repository"], "a" * 40)]


@pytest.mark.parametrize(
    ("tag", "commit", "message"),
    [
        ("v1.5.2", OLD_COMMIT, "not the locked"),
        (OLD_TAG, "f" * 40, "not the locked"),
    ],
)
def test_an_older_lock_with_a_mismatched_pin_still_fails(
    tmp_path, monkeypatch, tag, commit, message
):
    lock = _lock_with_pin(tag, commit)
    assert _read_error(lock, tmp_path) is None
    problems, _calls = _install(monkeypatch, _old_verifier, lock, tmp_path)
    assert problems and any(message in p for p in problems), problems


def test_a_malformed_pin_is_still_refused_by_the_lock_reader(tmp_path):
    lock = _lock_with_pin()
    del lock["evaluators"]["livingproof-evaluator-scenario"]["commit"]
    assert "livingproof-evaluator-scenario" in (_read_error(lock, tmp_path) or "")


def test_a_pin_against_this_verifier_fails_closed(tmp_path, monkeypatch):
    """This verifier requests the package only in the dev group, so a relock to it
    that keeps the pin is refused rather than silently ignored."""
    lock = _lock_with_pin("v1.9.0", "869d2506bae08fc5345ee1d0a1d7c8241670a8d9")
    problems, _calls = _install(monkeypatch, _this_verifier, lock, tmp_path)
    assert any("does not request livingproof-evaluator-scenario" in p for p in problems), problems


def test_the_pin_alone_starts_no_scenario_job_and_writes_no_card(tmp_path):
    for job in ("scenario-evaluator", "scenario-media"):
        condition = SCENARIO["jobs"][job]["if"]
        assert "inputs.evaluators != ''" in condition, (job, condition)
        assert "evaluator-commit" not in condition, (job, condition)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"lock": {"content": {"scenario": "walk-corner@0.1.0"}}}))
    assert (
        route_lines(
            RUN_INTEGRITY + "\n",
            manifest,
            fetch=_schema_fetch,
            resolve=_resolve,
            run=_no_branch,
            injected={RUN_INTEGRITY: INTEGRITY.read_bytes()},
        )
        == "skip"
    )


def _runtime_imports() -> list[str]:
    found = []
    for path in sorted((ROOT / "src").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            if any(n.split(".")[0] == "livingproof_evaluator_scenario" for n in names):
                found.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    return found


@pytest.mark.xfail(
    strict=True,
    reason="PR 306 High: grades.py imports livingproof_evaluator_scenario.checks, "
    "now a dev-group-only package",
)
def test_the_verifier_source_does_not_import_the_scenario_package():
    assert _runtime_imports() == []


def test_declared_evaluate_and_grades_import_without_the_scenario_package():
    """A runtime-only install (no dev group) can import the loader modules."""
    script = (
        "import importlib.abc, importlib.machinery, sys\n"
        "class Block(importlib.abc.MetaPathFinder):\n"
        "    def find_spec(self, fullname, path, target=None):\n"
        "        if fullname == 'livingproof_evaluator_scenario' or "
        "fullname.startswith('livingproof_evaluator_scenario.'):\n"
        "            raise ModuleNotFoundError(fullname)\n"
        "        return None\n"
        "sys.meta_path.insert(0, Block())\n"
        "for name in list(sys.modules):\n"
        "    if name == 'livingproof_evaluator_scenario' or "
        "name.startswith('livingproof_evaluator_scenario.') "
        "or name.startswith('capability_verifier'):\n"
        "        del sys.modules[name]\n"
        "import capability_verifier.declared\n"
        "import capability_verifier.evaluate\n"
        "import capability_verifier.grades\n"
        "import capability_verifier.evaluators\n"
        "print('ok')\n"
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    done = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert done.returncode == 0, done.stderr or done.stdout
    assert done.stdout.strip() == "ok"


def _fake_run(calls):
    def run(command, **kwargs):
        calls.append(list(command))
        if command[:2] == ["git", "ls-remote"]:
            return _no_branch(command, **kwargs)
        if command[0] == "uv" and command[1] == "pip":
            _plant(Path(command[4]), "livingproof-evaluator-scenario", "1.6.0", COMMIT)
        return subprocess.CompletedProcess(command, 0, "", "")

    return run


def _run_corner(manifest: Path, tmp_path: Path, calls: list):
    return run_lines(
        LINE + "\n",
        evidence=manifest,
        out=tmp_path / "out",
        work=tmp_path / "work",
        phase="trial",
        kind="scenario",
        specs_root=ROOT / ".specs-hallway",
        worlds_root=ROOT / ".worlds",
        fetch=lambda url: _schema_fetch(url),
        resolve=_resolve,
        run=_fake_run(calls),
        injected={LINE: NO_ROOTS.read_bytes()},
    )


@pytest.mark.xfail(
    strict=True,
    reason="PR 306 High: a world-graded run goes to a descriptor with no world or "
    "worlds_root argument (G1/VRA pin v1.6.0) and is graded as walk-hallway",
)
def test_a_world_graded_run_is_not_given_to_a_descriptor_that_cannot_see_the_world(tmp_path):
    calls: list = []
    try:
        records = _run_corner(copy.deepcopy(CORNER), tmp_path, calls)
    except Refusal:
        return
    assert not any("-m" in c for c in calls), "the evaluator ran without the world"
    assert all(r.outcome in {"refused", "skipped"} for r in records)


@pytest.mark.xfail(
    strict=True,
    reason="PR 306 Medium: an unsupported walk-corner run (no trials) is refused on "
    "route_length; the removed wrapper wrote UNSUPPORTED.txt and exited 0",
)
def test_an_unsupported_world_graded_run_with_no_trials_is_not_refused(tmp_path):
    calls: list = []
    _run_corner(UNSUPPORTED_CORNER, tmp_path, calls)
