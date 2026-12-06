# SPDX-License-Identifier: Apache-2.0
"""The released image:<version> index carries SLSA build provenance (issue 426).

The image release only had the in-toto release attestation, so a consumer that loads the build
provenance of the image digest (the verification reports Action) hard-errored. hallway-image-merge
attests the exact index digest it created and pushes the attestation to the registry.

This is a YAML-shape test: the change is a workflow step and two job permissions, with no code
of its own to exercise, so reading the workflow is the only gate that fails when it is reverted.
The action reference is not asserted; versions move with Renovate.
"""

from pathlib import Path

import yaml

ROOT = Path(__file__).parents[1]
JOB = yaml.safe_load((ROOT / ".github/workflows/verify.yml").read_text())["jobs"][
    "hallway-image-merge"
]
IMAGE = "ghcr.io/living-proof-labs/capability-verifier"


def step_index(predicate):
    matches = [i for i, step in enumerate(JOB["steps"]) if predicate(step)]
    assert len(matches) == 1, matches
    return matches[0]


def attest_index():
    return step_index(
        lambda step: str(step.get("uses", "")).startswith("actions/attest-build-provenance@")
    )


def test_the_job_may_mint_an_oidc_token_and_write_attestations():
    assert JOB["permissions"]["id-token"] == "write"
    assert JOB["permissions"]["attestations"] == "write"


def test_the_index_digest_is_attested_after_it_is_created():
    create = step_index(lambda step: step.get("id") == "create")
    assert "docker buildx imagetools create -t" in JOB["steps"][create]["run"]
    assert JOB["env"]["IMAGE"] == IMAGE
    assert attest_index() > create


def test_the_attestation_names_the_image_and_is_pushed_to_the_registry():
    options = JOB["steps"][attest_index()]["with"]
    assert options["subject-name"] == IMAGE
    assert options["subject-digest"] == "${{ steps.create.outputs.digest }}"
    assert options["push-to-registry"] is True
