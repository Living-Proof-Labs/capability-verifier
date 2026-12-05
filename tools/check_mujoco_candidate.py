# SPDX-License-Identifier: Apache-2.0
"""Exercise Verifier against a verified MuJoCo wheel already installed offline."""

from __future__ import annotations

import argparse
import hashlib
import importlib
import importlib.metadata
import json
import sys
import tempfile
from email.parser import BytesParser
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from packaging.requirements import Requirement
from packaging.version import Version

ROOT = Path(__file__).resolve().parents[1]
NAME = "livingproof-sim-mujoco"
MODULE = "livingproof_sim_mujoco"
CASES = {"unitree-g1-stock": "FAIL", "unitree-g1-playground": "PASS"}


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise ValueError(reason)


def verify_candidate(wheel: Path, expected_hash: str):
    with wheel.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    require(digest == expected_hash, "Candidate SHA-256 differs from the verified release")
    with ZipFile(wheel) as archive:
        (member,) = [n for n in archive.namelist() if n.endswith(".dist-info/METADATA")]
        metadata = BytesParser().parsebytes(archive.read(member))
        require(metadata["Name"] == NAME, "Expected a livingproof-sim-mujoco wheel")
        version = Version(metadata.get("Version", ""))
        require(
            len(version.release) == 3 and str(version) == ".".join(map(str, version.release)),
            "Expected a stable X.Y.Z wheel",
        )
        require(
            not any(Requirement(req).url for req in metadata.get_all("Requires-Dist", [])),
            "Candidate has a direct URL dependency and is not ready for PyPI consumption",
        )
        dist = importlib.metadata.distribution(NAME)
        require(dist.version == str(version), "Installed candidate version differs from wheel")
        modules = []
        for name in ("evidence", "pins", "media"):
            relative = f"{MODULE}/{name}.py"
            path = Path(dist.locate_file(relative)).resolve()
            require(
                path.is_relative_to(Path(sys.prefix).resolve())
                and path.read_bytes() == archive.read(relative),
                f"Installed {name} is not the candidate wheel's file",
            )
            module = importlib.import_module(f"{MODULE}.{name}")
            require(Path(module.__file__).resolve() == path, f"{name} is shadowed by another copy")
            modules.append(module)
    return version, modules


def check_pins(pins) -> None:
    def refuse_download(*_args, **_kwargs):
        raise ValueError("Unexpected network request from the cached-model pin check")

    with tempfile.TemporaryDirectory(prefix="verifier-pins-") as path:
        root = Path(path)
        dest = root / "models"
        dest.mkdir()
        model = dest / "cached.txt"
        content = b"already verified model fixture\n"
        model.write_bytes(content)
        groups = {
            "fixture": {
                "dest": "models",
                "files": {
                    "cached.txt": {
                        "sha256": hashlib.sha256(content).hexdigest(),
                        "bytes": len(content),
                        "url": "https://example.invalid/cached.txt",
                    }
                },
            }
        }
        (root / "pins.json").write_text(json.dumps({"groups": groups}))
        require(pins.fetch(root, opener=refuse_download) == [model], "Cached pin check changed")


def check_fixtures(evidence, media) -> None:
    sys.path.insert(0, str(ROOT / "src"))
    from capability_verifier import bundle_hashes

    for case, grade in CASES.items():
        folder = ROOT / "tests/fixtures/lpv-run-43402628666" / case
        source = folder / "evidence"
        report = folder / "verification.json"
        require(bool(evidence.declared_hashes(source)), f"{case}: no declared evidence hashes")
        require(not bundle_hashes.unresolved(source), f"{case}: evidence hashes do not resolve")
        require(
            not bundle_hashes.unresolved_report(report, source),
            f"{case}: verification evidence hashes do not resolve",
        )
        observed = media.pick(json.loads(report.read_text()))
        require(observed == {1: grade}, f"{case}: media selection changed: {observed}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path, help="Original wheel from a verified immutable release")
    parser.add_argument("--sha256", required=True, help="Expected SHA-256 from the trusted release")
    args = parser.parse_args()

    def deny_network(event, _args):
        if event in {"socket.connect", "socket.getaddrinfo"}:
            raise RuntimeError("Network access is disabled in the candidate smoke")

    sys.addaudithook(deny_network)
    try:
        version, (evidence, pins, media) = verify_candidate(args.wheel, args.sha256)
        check_pins(pins)
        check_fixtures(evidence, media)
    except (BadZipFile, ImportError, KeyError, OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"MuJoCo candidate refused: {exc}\n")
    print(f"MuJoCo {version}: retained evidence hashes, cached pins and media selection passed")


if __name__ == "__main__":
    main()
