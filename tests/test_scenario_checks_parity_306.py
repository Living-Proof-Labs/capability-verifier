# SPDX-License-Identifier: Apache-2.0
"""PR 306 recheck: in-tree verify-time Scenario checks and the built wheel.

965b71f moved the verify-time checks into ``capability_verifier.scenario_checks``
(a copy of livingproof-evaluator-scenario v1.9.0). These tests keep that copy
honest against the package it was copied from, and check that a runtime-only
install (the wheel, or ``uv pip install .`` as the hallway image does) carries
the data files the modules read.
"""

from __future__ import annotations

import importlib.metadata
import json
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "capability_verifier"
PACKAGE_VERSION = "1.9.0"


def _manifests() -> list[Path]:
    found = []
    for path in sorted((ROOT / "tests/fixtures").glob("**/manifest.json")):
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(document, dict) and "trials" in document and "lock" in document:
            found.append(path)
    return found


MANIFESTS = _manifests()


def _verify(path: Path):
    from capability_verifier import grades

    try:
        return grades.verify(path)
    except Exception as error:  # noqa: BLE001 - the error itself must match too
        return ["error", type(error).__name__, str(error)]


def test_the_copied_checks_name_the_dev_group_scenario_version():
    pytest.importorskip("livingproof_evaluator_scenario")
    docstring = (SRC / "scenario_checks.py").read_text(encoding="utf-8")
    assert f"livingproof-evaluator-scenario v{PACKAGE_VERSION}" in docstring
    assert importlib.metadata.version("livingproof-evaluator-scenario") == PACKAGE_VERSION


def test_there_are_world_graded_and_hallway_fixture_manifests():
    names = {str(path.relative_to(ROOT)) for path in MANIFESTS}
    assert any("/corner/" in name for name in names)
    assert any("lpv-run-43402628666" in name for name in names)
    assert len(names) >= 10


@pytest.mark.parametrize(
    "manifest", MANIFESTS, ids=lambda p: str(p.relative_to(ROOT / "tests/fixtures"))
)
def test_in_tree_checks_grade_like_scenario_v1_9_0(manifest, monkeypatch):
    package = pytest.importorskip("livingproof_evaluator_scenario.checks")
    from capability_verifier import grades

    in_tree = _verify(manifest)
    for name in ("EVALUATE", "_seed", "assess", "assessment", "failure"):
        monkeypatch.setattr(grades, name, getattr(package, name))
    from_package = _verify(manifest)
    assert json.dumps(in_tree, sort_keys=True, default=str) == json.dumps(
        from_package, sort_keys=True, default=str
    )


def _data_files_read_next_to_modules() -> set[str]:
    names = set()
    for module in SRC.glob("*.py"):
        text = module.read_text(encoding="utf-8")
        names.update(re.findall(r'with_name\(\s*"([^"]+)"\s*\)', text))
    return names


def test_modules_read_data_files_next_to_themselves():
    assert "scenario_recorded_parameters.json" in _data_files_read_next_to_modules()


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="PR 306 recheck High: the wheel (and `uv pip install .` in the hallway "
    "image) omits scenario_recorded_parameters.json, so importing grades fails",
)
def test_the_built_wheel_carries_every_data_file_the_modules_read(tmp_path):
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is not on PATH")
    source = tmp_path / "cv"
    source.mkdir()
    for name in ("pyproject.toml", "uv.lock", "README.md", "LICENSE"):
        if (ROOT / name).is_file():
            shutil.copy2(ROOT / name, source / name)
    shutil.copytree(
        ROOT / "src", source / "src", ignore=shutil.ignore_patterns("__pycache__", "*.egg-info")
    )
    out = tmp_path / "dist"
    subprocess.run(
        [uv, "build", "--wheel", "--out-dir", str(out), str(source)],
        check=True,
        capture_output=True,
        timeout=600,
    )
    (wheel,) = out.glob("*.whl")
    with zipfile.ZipFile(wheel) as archive:
        shipped = {
            Path(name).name
            for name in archive.namelist()
            if name.startswith("capability_verifier/")
        }
    missing = sorted(_data_files_read_next_to_modules() - shipped)
    assert missing == []
