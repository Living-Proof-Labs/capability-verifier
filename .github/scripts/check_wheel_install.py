#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build the wheel, install it into a clean venv, import every module, and verify (#309).

The checkout is the build source and the evidence/catalog tree only. The
installed package must come from the wheel, with runtime dependencies only:
no dev group, no editable install, and no repo ``src/`` on ``sys.path``.

    check_wheel_install.py

Builds the wheel, installs it without overrides outside the checkout, checks
imports and package data, verifies retained inputs, and executes a local Git
fixture through the public declaration/install/result contract. The fixture
verdicts exercise orchestration; they are not robot health judgments.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "capability_verifier"
PACKAGE = "capability_verifier"
HALLWAY = ROOT / "tests" / "fixtures" / "hallway" / "evidence-2.0.0" / "manifest.json"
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


def install_wheel(wheel: Path, venv: Path) -> Path:
    python = venv / "bin" / "python"
    subprocess.run(["uv", "venv", "-q", "--python", "3.12", str(venv)], check=True)
    env = os.environ.copy()
    env["VIRTUAL_ENV"] = str(venv)
    env.pop("PYTHONPATH", None)
    # Install from a directory that is not the repo, so uv does not read the
    # project's dev group or add the checkout as a source.
    command = ["uv", "pip", "install", "--python", str(python), str(wheel)]
    install_with_archive_retry(command, venv, env)
    return python


def install_with_archive_retry(command: list[str], cwd: Path, env: dict) -> None:
    """Retry only the observed GitHub release ZIP transport failure, at most twice.

    Each retry gets a fresh cache, not a dependency/source override. All normal
    resolver, package, TLS and archive checks still run. Other failures stop.
    """
    with tempfile.TemporaryDirectory(prefix="cv-wheel-fetch-") as scratch:
        for attempt in range(3):
            attempt_env = dict(env)
            if attempt:
                attempt_env["UV_CACHE_DIR"] = str(Path(scratch) / str(attempt))
            result = subprocess.run(
                command, cwd=cwd, env=attempt_env, capture_output=True, text=True, check=False
            )
            sys.stdout.write(result.stdout)
            sys.stderr.write(result.stderr)
            if result.returncode == 0:
                return
            observed = (
                "https://github.com/" in result.stderr
                and "/releases/download/" in result.stderr
                and "Encountered an unexpected header" in result.stderr
                and "expected: 0x4034b50" in result.stderr
            )
            if not observed or attempt == 2:
                raise subprocess.CalledProcessError(result.returncode, command)
            print(
                f"Release wheel ZIP fetch failed; retry {attempt + 1}/2 with a fresh cache",
                file=sys.stderr,
            )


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
    # The public command refuses an existing output directory.
    out.parent.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["PYTHONNOUSERSITE"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.setdefault("LIVINGPROOF_VERIFIER_VERSION", "dev")
    subprocess.run(
        [str(python), "-m", "capability_verifier.run", str(manifest), str(out)],
        cwd=out.parent,
        check=True,
        env=env,
    )
    written = out / "judgments.json"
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
        run_verify(python, HALLWAY, tmp / "out" / "hallway")
        run_verify(python, CORNER, tmp / "out" / "corner")
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)
        env["PYTHONNOUSERSITE"] = "1"
        env.setdefault("LIVINGPROOF_VERIFIER_VERSION", "dev")
        env.setdefault(
            "SOURCE_COMMIT",
            subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        )
        subprocess.run(
            [str(python), str(ROOT / "tools/consumer_smoke.py"), str(tmp / "consumer")],
            cwd=tmp,
            env=env,
            check=True,
        )
    print("wheel-install gate passed")


if __name__ == "__main__":
    main()
