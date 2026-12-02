# SPDX-License-Identifier: Apache-2.0
"""Exercise the release metadata entry point with real source and image digests."""

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from test_guidelines_pins import REPO, pinned_versions

ROOT = Path(__file__).parents[1]


def test_release_job_uses_verified_image_not_removed_archive_families():
    workflow = yaml.safe_load((ROOT / ".github/workflows/verify.yml").read_text())
    job = workflow["jobs"]["release-reports"]
    assert "needs.hallway-image-verify.result == 'success'" in job["if"]
    assert "needs.report.result == 'success'" in job["if"]
    text = str(job)
    assert "download-artifact" not in text
    assert "release-runs" not in text
    assert "reports/report" not in text
    assert 'test "$RELEASE_COMMIT" = "$GITHUB_SHA"' in text
    assert job["steps"][0]["with"]["ref"] == "${{ needs.release.outputs.git-tag }}"
    publisher = job["steps"][-1]
    (ref,) = pinned_versions(workflow)
    assert publisher["uses"] == f"{REPO}/.github/actions/publish-draft-release@{ref}"
    assert publisher["with"]["asset-policy"] == "strict"
    assert publisher["with"]["assets"].split() == [
        "release-image/release-image.json",
        "release-image/image-index.json",
        "release-image/SHA256SUMS",
    ]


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
