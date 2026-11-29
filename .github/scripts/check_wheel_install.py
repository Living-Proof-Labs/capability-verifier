#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build the wheel, install it into a clean venv, import every module, and verify (#309).

The checkout is the build source and the evidence/catalog tree only. The
installed package must come from the wheel, with runtime dependencies only:
no dev group, no editable install, and no repo ``src/`` on ``sys.path``.

    check_wheel_install.py

Fetches each fixture's declared catalogs, builds the
wheel, installs it into a temporary venv, imports every
``capability_verifier`` module, checks that every package-data file under
``src/capability_verifier`` is in the install (and that the refusal schema
loads), and runs ``tools/verify_hallway.py`` on one hallway fixture and one
corner fixture.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "capability_verifier"
PACKAGE = "capability_verifier"
HALLWAY = (
    ROOT
    / "tests"
    / "fixtures"
    / "lpv-run-43402628666"
    / "unitree-g1-stock"
    / "evidence"
    / "manifest.json"
)
CORNER = ROOT / "tests" / "fixtures" / "corner" / "g1-stock" / "manifest.json"
REFUSAL_SCHEMA = "livingproof-verification-refusal-0.1.schema.json"


def package_data_files() -> list[Path]:
    """Non-Python files shipped next to the package modules."""
    found = []
    for path in sorted(SRC.rglob("*")):
        if path.is_file() and path.suffix != ".py" and path.name != "__pycache__":
            if path.suffix == ".pyc" or "__pycache__" in path.parts:
                continue
            found.append(path)
    return found


def wheel_data_names(wheel: Path) -> set[str]:
    with zipfile.ZipFile(wheel) as archive:
        return set(archive.namelist())


def expected_wheel_data() -> set[str]:
    names = set()
    for path in package_data_files():
        names.add(f"{PACKAGE}/{path.relative_to(SRC).as_posix()}")
    return names


def build_wheel(dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["uv", "build", "--wheel", "--out-dir", str(dest)],
        cwd=ROOT,
        check=True,
    )
    wheels = list(dest.glob("capability_verifier-*.whl"))
    if len(wheels) != 1:
        raise SystemExit(f"expected one wheel in {dest}, got {wheels}")
    return wheels[0]


def fetch_catalogs(manifest: Path) -> None:
    """Checkout the specs and world the evidence lock declared."""
    subprocess.run(
        [sys.executable, str(ROOT / "tools" / "fetch_hallway_specs.py"), "--from", str(manifest)],
        cwd=ROOT,
        check=True,
    )


def dependency_overrides(dest: Path) -> Path:
    """The project's uv override-dependencies, as a requirements file.

    ``livingproof-evaluator-scenario`` v1.5.3 requests the parameter package at
    specs v2.2.0, and this verifier pins v2.3.0 (the bytes are identical).
    Installing the wheel outside the repo would see both URLs unless the same
    override in pyproject.toml is applied.
    """
    document = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    lines = document["tool"]["uv"]["override-dependencies"]
    path = dest / "overrides.txt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def install_wheel(wheel: Path, venv: Path) -> Path:
    python = venv / "bin" / "python"
    subprocess.run(["uv", "venv", "-q", "--python", "3.12", str(venv)], check=True)
    env = os.environ.copy()
    env["VIRTUAL_ENV"] = str(venv)
    env.pop("PYTHONPATH", None)
    overrides = dependency_overrides(venv)
    # Install from a directory that is not the repo, so uv does not read the
    # project's dev group or add the checkout as a source.
    subprocess.run(
        [
            "uv",
            "pip",
            "install",
            "--python",
            str(python),
            "--overrides",
            str(overrides),
            str(wheel),
        ],
        cwd=venv,
        check=True,
        env=env,
    )
    return python


def check_install(python: Path, venv: Path) -> None:
    source = f"""
import importlib
import os
import pkgutil
import sys
from pathlib import Path

venv = Path({str(venv)!r})
src = Path({str(SRC)!r})
expected = {[str(p.relative_to(SRC)) for p in package_data_files()]!r}

# cwd is not the repo; fail if the checkout leaked onto sys.path.
src_root = src.parent
for entry in sys.path:
    try:
        resolved = Path(entry).resolve()
    except OSError:
        continue
    if resolved == src_root or src_root in resolved.parents:
        raise SystemExit(f"repo src is on sys.path: {{entry}}")

import capability_verifier

installed = Path(capability_verifier.__file__).resolve()
if venv.resolve() not in installed.parents:
    raise SystemExit(f"capability_verifier loaded from {{installed}}, not {{venv}}")

importlib.import_module("capability_verifier")
package = importlib.import_module("capability_verifier")
loaded = ["capability_verifier"]
# plugin.py is the livingproof entry point; Click comes with livingproof and
# is not a runtime dependency of a wheel-only install.
skip = {{"capability_verifier.plugin"}}
for module in pkgutil.walk_packages(package.__path__, package.__name__ + "."):
    if module.name in skip:
        loaded.append(module.name + " (skipped; livingproof entry point)")
        continue
    importlib.import_module(module.name)
    loaded.append(module.name)
print("imported", ", ".join(loaded))

pkg_dir = installed.parent
for relative in expected:
    path = pkg_dir / relative
    if not path.is_file():
        raise SystemExit(f"package data missing from the install: {{relative}}")
    source_bytes = (src / relative).read_bytes()
    if path.read_bytes() != source_bytes:
        raise SystemExit(f"package data differs from the source tree: {{relative}}")

from capability_verifier import refusal

refusal.document_schema()
print("loaded", {REFUSAL_SCHEMA!r})
"""
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["PYTHONNOUSERSITE"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    work = venv / "work"
    work.mkdir(parents=True, exist_ok=True)
    subprocess.run([str(python), "-c", source], cwd=work, check=True, env=env)


def run_verify(python: Path, manifest: Path, out: Path) -> None:
    # verify_hallway.py refuses an out path that already exists.
    out.parent.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["PYTHONNOUSERSITE"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.setdefault("LIVINGPROOF_VERIFIER_VERSION", "dev")
    subprocess.run(
        [
            str(python),
            str(ROOT / "tools" / "verify_hallway.py"),
            str(manifest),
            str(out),
            "--declared",
        ],
        cwd=out.parent,
        check=True,
        env=env,
    )
    written = out / "verification.json"
    if not written.is_file():
        raise SystemExit(f"verify wrote no {written}")
    print(f"verified {manifest} -> {written}")


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="cv-wheel-install-") as raw:
        tmp = Path(raw)
        wheel = build_wheel(tmp / "dist")
        missing = expected_wheel_data() - wheel_data_names(wheel)
        if missing:
            raise SystemExit("wheel is missing package data: " + ", ".join(sorted(missing)))
        python = install_wheel(wheel, tmp / "venv")
        check_install(python, tmp / "venv")
        fetch_catalogs(HALLWAY)
        run_verify(python, HALLWAY, tmp / "out" / "hallway")
        fetch_catalogs(CORNER)
        run_verify(python, CORNER, tmp / "out" / "corner")
    print("wheel-install gate passed")


if __name__ == "__main__":
    main()
