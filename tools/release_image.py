# SPDX-License-Identifier: Apache-2.0
"""Bind the verified release image index to its exact source tag and commit."""

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path


def prepare(tag, commit, image, digest, index, output):
    if not re.fullmatch(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", tag):
        raise ValueError("expected a stable release tag")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("expected an exact release commit")
    for ref in ("HEAD", f"refs/tags/{tag}^{{commit}}"):
        actual = subprocess.check_output(["git", "rev-parse", ref], text=True).strip()
        if actual != commit:
            raise ValueError(f"{ref} differs from release commit")
    if not re.fullmatch(r"ghcr\.io/living-proof-labs/capability-verifier(?:-hallway)?", image):
        raise ValueError("unexpected verifier image repository")
    raw = index.read_bytes()
    if digest != "sha256:" + hashlib.sha256(raw).hexdigest():
        raise ValueError("image index digest mismatch")
    subprocess.run(["python3", ".github/scripts/hallway_index_platforms.py"], input=raw, check=True)
    metadata = {
        "repository": "Living-Proof-Labs/capability-verifier",
        "tag": tag,
        "commit": commit,
        "image": f"{image}:{tag[1:]}@{digest}",
        "platforms": ["linux/amd64", "linux/arm64"],
    }
    output.mkdir(parents=True, exist_ok=False)
    (output / "image-index.json").write_bytes(raw)
    (output / "release-image.json").write_text(json.dumps(metadata, indent=2) + "\n")
    (output / "SHA256SUMS").write_text(
        "".join(
            f"{hashlib.sha256((output / name).read_bytes()).hexdigest()}  {name}\n"
            for name in ("image-index.json", "release-image.json")
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("tag", "commit", "image", "digest"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--index", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    prepare(**vars(parser.parse_args()))


if __name__ == "__main__":
    main()
