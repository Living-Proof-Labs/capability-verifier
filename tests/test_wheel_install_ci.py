# SPDX-License-Identifier: Apache-2.0
"""CI installs the verifier from a built wheel, not the source tree (#309).

A wheel built from main omits the JSON schemas next to the modules, so a
runtime-only install cannot load ``livingproof-verification-refusal/0.1``.
The ``wheel-install`` job must catch that before a release.
"""

from __future__ import annotations

import shutil
import subprocess
import zipfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "verify.yml"
SCRIPT = ROOT / ".github" / "scripts" / "check_wheel_install.py"
PACKAGE_DATA = (
    "capability_verifier/livingproof-verification-refusal-0.1.schema.json",
    "capability_verifier/livingproof-evidence-ending-0.1.schema.json",
)


def _jobs() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]


def test_the_wheel_install_job_gates_release_and_the_verification_gate():
    jobs = _jobs()
    job = jobs["wheel-install"]
    assert job["runs-on"] in {"ubuntu-24.04", "ubuntu-latest"}
    text = WORKFLOW.read_text(encoding="utf-8")
    block = text.split("\n  wheel-install:\n", 1)[1].split("\n  verification-gate:\n", 1)[0]
    assert "check_wheel_install.py" in block
    assert "astral-sh/setup-uv@" in block
    assert "python-version" in block and "3.12" in block
    assert "wheel-install" in jobs["release"]["needs"]
    assert "wheel-install" in jobs["verification-gate"]["needs"]


def test_the_wheel_install_script_installs_a_clean_runtime_only_venv():
    text = SCRIPT.read_text(encoding="utf-8")
    assert '"pip"' in text and '"install"' in text
    assert '"uv"' in text
    assert "dev group" in text or "dependency-groups" in text or "no dev group" in text
    assert "walk_packages" in text
    assert "refusal.document_schema" in text
    assert "tools/verify_hallway.py" in text or "verify_hallway.py" in text
    assert "evidence-2.0.0" in text
    assert "corner" in text and "g1-stock" in text
    assert "PYTHONPATH" in text
    assert "repo src is on sys.path" in text or "src is on sys.path" in text
    assert "--overrides" in text
    assert "override-dependencies" in text


def test_the_built_wheel_includes_package_data_json(tmp_path):
    """A wheel built the way CI builds it must ship the schemas next to the modules."""
    work = tmp_path / "src-tree"
    work.mkdir()
    shutil.copy(ROOT / "pyproject.toml", work / "pyproject.toml")
    license_file = ROOT / "LICENSE"
    if license_file.is_file():
        shutil.copy(license_file, work / "LICENSE")
    shutil.copytree(ROOT / "src", work / "src")
    out = tmp_path / "dist"
    subprocess.run(
        ["uv", "build", "--wheel", "--out-dir", str(out)],
        cwd=work,
        check=True,
    )
    wheels = list(out.glob("capability_verifier-*.whl"))
    assert len(wheels) == 1, wheels
    with zipfile.ZipFile(wheels[0]) as archive:
        names = set(archive.namelist())
    missing = [name for name in PACKAGE_DATA if name not in names]
    assert missing == [], f"wheel is missing package data: {missing}"


def test_every_non_python_file_under_src_ships_in_the_wheel(tmp_path):
    """Every data file next to the modules is in the wheel, and nothing outside the package is.

    Generalises the two named schemas above, so a new data file under
    ``src/capability_verifier`` that the package-data globs miss fails here.
    """
    work = tmp_path / "src-tree"
    work.mkdir()
    shutil.copy(ROOT / "pyproject.toml", work / "pyproject.toml")
    license_file = ROOT / "LICENSE"
    if license_file.is_file():
        shutil.copy(license_file, work / "LICENSE")
    shutil.copytree(
        ROOT / "src", work / "src", ignore=shutil.ignore_patterns("__pycache__", "*.pyc")
    )
    out = tmp_path / "dist"
    subprocess.run(["uv", "build", "--wheel", "--out-dir", str(out)], cwd=work, check=True)
    (wheel,) = out.glob("capability_verifier-*.whl")
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
    package = work / "src" / "capability_verifier"
    expected = {
        f"capability_verifier/{path.relative_to(package).as_posix()}"
        for path in package.rglob("*")
        if path.is_file() and path.suffix != ".py"
    }
    assert expected, "expected at least one data file under src/capability_verifier"
    assert sorted(expected - names) == []
    tops = {name.split("/", 1)[0] for name in names}
    assert {top for top in tops if not top.endswith(".dist-info")} == {"capability_verifier"}
