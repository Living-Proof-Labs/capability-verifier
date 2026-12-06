# SPDX-License-Identifier: Apache-2.0
"""Keep ordinary PyPI updates on the shared consumer batch."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SELF_IMAGE = "ghcr.io/living-proof-labs/capability-verifier-hallway"
BATCH_FIELDS = {"schedule", "groupName", "groupSlug", "updateNotScheduled"}


def test_only_hallway_self_image_overrides_batching():
    config = json.loads((ROOT / "renovate.json").read_text(encoding="utf-8"))
    assert "pep621" in config["enabledManagers"]
    assert not BATCH_FIELDS.intersection(config)
    scoped = [rule for rule in config["packageRules"] if BATCH_FIELDS.intersection(rule)]
    assert len(scoped) == 1
    assert scoped[0]["matchPackageNames"] == [SELF_IMAGE]
