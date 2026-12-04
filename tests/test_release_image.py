# SPDX-License-Identifier: Apache-2.0
"""Exercise the release metadata entry point with real source and image digests."""

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]


@pytest.mark.parametrize("failure", [None, "digest", "commit", "platform", "tag"])
def test_actual_metadata_entry_point(tmp_path, failure):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "--allow-empty",
            "-qm",
            "fixture",
        ],
        cwd=tmp_path,
        check=True,
    )
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=tmp_path, text=True).strip()
    subprocess.run(["git", "tag", "v6.0.1"], cwd=tmp_path, check=True)
    helper = tmp_path / ".github/scripts"
    helper.mkdir(parents=True)
    shutil.copyfile(
        ROOT / ".github/scripts/hallway_index_platforms.py", helper / "hallway_index_platforms.py"
    )
    arches = ["amd64"] if failure == "platform" else ["amd64", "arm64"]
    raw = json.dumps(
        {"manifests": [{"platform": {"os": "linux", "architecture": a}} for a in arches]}
    ).encode()
    index = tmp_path / "index.json"
    index.write_bytes(raw)
    digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    output = tmp_path / "release-image"
    done = subprocess.run(
        [
            sys.executable,
            str(ROOT / "tools/release_image.py"),
            "--tag",
            "v6.0.2" if failure == "tag" else "v6.0.1",
            "--commit",
            "a" * 40 if failure == "commit" else commit,
            "--image",
            "ghcr.io/living-proof-labs/capability-verifier-hallway",
            "--digest",
            "sha256:" + "0" * 64 if failure == "digest" else digest,
            "--index",
            str(index),
            "--output",
            str(output),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    if failure:
        assert done.returncode != 0
        assert not output.exists()
    else:
        assert done.returncode == 0, done.stderr
        metadata = json.loads((output / "release-image.json").read_text())
        assert metadata["commit"] == commit
        assert metadata["image"].endswith(":6.0.1@" + digest)
        assert (output / "image-index.json").read_bytes() == raw
        subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=output, check=True)
