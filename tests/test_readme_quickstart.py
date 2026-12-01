# SPDX-License-Identifier: Apache-2.0
"""The checkout quickstart invokes the same declared consumer exercised in CI."""

from pathlib import Path

import yaml

ROOT = Path(__file__).parents[1]


def test_readme_and_ci_share_declared_consumer_entry_point():
    text = (ROOT / "README.md").read_text()
    jobs = yaml.safe_load((ROOT / ".github/workflows/verify.yml").read_text())["jobs"]
    assert "task consumer:smoke" in text
    assert "task consumer:smoke" in [s.get("run") for s in jobs["verify"]["steps"]]
    assert "verify" in jobs["release"]["needs"]
    assert "wheel-install" in jobs["release"]["needs"]
    assert "synthetic" in text
    assert "not new robot" in text
