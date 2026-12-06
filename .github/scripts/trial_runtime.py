# SPDX-License-Identifier: Apache-2.0
"""Validate the shared runtime and keep image identity separate from release locks."""

import argparse
import importlib.metadata
import json
import re
import sys
from pathlib import Path

IMAGE = re.compile(
    r"ghcr\.io/living-proof-labs/livingproof:"
    r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)-development@sha256:[0-9a-f]{64}"
)
PACKAGES = {
    "verifier": "livingproof-verifier",
    "reporter": "livingproof-capability-report",
    "runner": "livingproof-sim-mujoco",
}


def image_ref(ref):
    if not IMAGE.fullmatch(ref):
        raise ValueError(
            "livingproof-image must be a Living Proof development tag plus SHA-256 digest"
        )
    return ref


def strip_legacy_images(path):
    """Remove superseded image fields from generated copies, never from caller inputs."""
    doc = json.loads(path.read_text())
    for part in ("verifier", "reporter"):
        release = doc["releases"].get(part, {})
        release.pop("image", None)
        release.pop("digest", None)
    path.write_text(json.dumps(doc, indent=2) + "\n")


def runtime_packages(locks, installed=importlib.metadata.version):
    observed = {}
    for role, expected in locks:
        package = PACKAGES[role]
        try:
            version = installed(package)
        except importlib.metadata.PackageNotFoundError:
            raise ValueError(f"{package} is missing from the Living Proof image") from None
        if version != expected:
            raise ValueError(
                f"Living Proof image has {package} {version}, but this trial locks {expected}. "
                "Use a matching image or update the trial lock."
            )
        observed[package] = version
    return observed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    ref = sub.add_parser("image")
    ref.add_argument("ref")
    strip = sub.add_parser("strip")
    strip.add_argument("paths", nargs="+", type=Path)
    packages = sub.add_parser("packages")
    packages.add_argument("lock", type=Path, nargs="?")
    for role in PACKAGES:
        packages.add_argument(f"--{role}")
    packages.add_argument("--out", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "image":
            print(image_ref(args.ref))
        elif args.action == "strip":
            for path in args.paths:
                if path.is_file():
                    strip_legacy_images(path)
        else:
            roles = [(role, getattr(args, role)) for role in PACKAGES if getattr(args, role)]
            if args.lock:
                doc = json.loads(args.lock.read_text())
                roles.extend(
                    (role, doc["releases"][role]["tag"].removeprefix("v")) for role in ("runner",)
                )
            observed = runtime_packages(roles)
            text = json.dumps(observed, sort_keys=True)
            print(text)
            if args.out:
                args.out.parent.mkdir(parents=True, exist_ok=True)
                args.out.write_text(text + "\n")
    except (KeyError, OSError, ValueError) as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
