# SPDX-License-Identifier: Apache-2.0
"""The documented clean-cut entry point has no implicit grading evaluator."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]


def test_readme_documents_current_public_entry_point():
    text = (ROOT / "README.md").read_text()
    assert (
        "python -m capability_verifier.run evidence/manifest.json output --evaluators evaluators.txt"
        in text
    )
    assert "no grade" in text
    assert "synthetic" in text
    assert "task consumer:smoke" in text
    done = subprocess.run(
        [sys.executable, "-m", "capability_verifier.run", "--help"],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
    )
    assert done.returncode == 0
    assert "--evaluators" in done.stdout
    assert "--report-bundle" in done.stdout


def test_legacy_fixture_grading_is_not_advertised_as_current():
    text = (ROOT / "README.md").read_text()
    assert "task demo" not in text
    assert "test_reference" not in text
    assert "docs/declared-evaluators.md" in text
