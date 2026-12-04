# SPDX-License-Identifier: Apache-2.0
"""Published metadata and the lock allow 3.13; the upper cap is gone (#393)."""

from __future__ import annotations

import email
import subprocess
import tomllib
import zipfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def _specifier(value: str):
    from packaging.specifiers import SpecifierSet

    return SpecifierSet(value)


def _pyproject_requires_python() -> str:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return data["project"]["requires-python"]


def _lock_requires_python() -> str:
    for line in (ROOT / "uv.lock").read_text(encoding="utf-8").splitlines():
        if line.startswith("requires-python = "):
            return tomllib.loads(line)["requires-python"]
    raise AssertionError("uv.lock has no requires-python")


def _no_upper_bound(specifier: str) -> None:
    from packaging.specifiers import SpecifierSet
    from packaging.version import Version

    parsed = SpecifierSet(specifier)
    assert Version("3.12.0") in parsed
    assert Version("3.13.0") in parsed
    assert Version("4.0.0") in parsed
    assert not any(spec.operator in {"<", "<=", "~="} for spec in parsed)


def _floor_minor(specifier: str) -> str:
    from packaging.specifiers import SpecifierSet

    parsed = SpecifierSet(specifier)
    floors = []
    for spec in parsed:
        if spec.operator in {">=", ">"}:
            version = spec.version
            parts = version.split(".")
            floors.append(".".join(parts[:2]))
    assert floors, specifier
    return min(floors, key=lambda value: tuple(int(part) for part in value.split(".")))


def test_pyproject_and_lock_requires_python_have_no_upper_bound():
    declared = _pyproject_requires_python()
    locked = _lock_requires_python()
    _no_upper_bound(declared)
    _no_upper_bound(locked)
    assert _specifier(locked) == _specifier(declared)


def test_built_wheel_metadata_requires_python_has_no_upper_bound(tmp_path):
    out = tmp_path / "dist"
    subprocess.run(
        ["uv", "build", "--wheel", "--out-dir", str(out)],
        cwd=ROOT,
        check=True,
    )
    wheels = list(out.glob("livingproof_verifier-*.whl"))
    assert len(wheels) == 1, wheels
    with zipfile.ZipFile(wheels[0]) as archive:
        metadata_name = next(
            name for name in archive.namelist() if name.endswith(".dist-info/METADATA")
        )
        message = email.message_from_bytes(archive.read(metadata_name))
    requires = message["Requires-Python"]
    assert requires is not None
    _no_upper_bound(requires)
    assert _specifier(requires) == _specifier(_pyproject_requires_python())


def test_ci_runs_functional_tests_on_the_floor_and_on_3_13():
    jobs = yaml.safe_load((ROOT / ".github/workflows/verify.yml").read_text(encoding="utf-8"))[
        "jobs"
    ]
    job = jobs["functional-python"]
    floor = _floor_minor(_pyproject_requires_python())
    expected = [floor] if floor == "3.13" else [floor, "3.13"]
    assert job["strategy"]["matrix"]["python"] == expected
    assert "functional-python" in jobs["release"]["needs"]
    assert "functional-python" in jobs["verification-gate"]["needs"]
    step_text = "\n".join(step.get("run", "") for step in job["steps"])
    assert "uv sync --locked" in step_text
    assert "pytest tests/test_declared_pipeline.py" in step_text
    assert "check_wheel_install.py" in step_text
    assert "python-version" in str(job)
    from packaging.version import Version

    declared = _specifier(_pyproject_requires_python())
    for version in expected:
        assert Version(f"{version}.0") in declared
