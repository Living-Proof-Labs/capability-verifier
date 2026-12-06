# SPDX-License-Identifier: Apache-2.0
"""Keep the reusable trial's image pin independent of its installed versions."""

import importlib.metadata
import importlib.util
import json
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".github" / "scripts" / "trial_runtime.py"
SPEC = importlib.util.spec_from_file_location("trial_runtime", SCRIPT)
runtime = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runtime)


def workflow(name):
    return yaml.safe_load((ROOT / ".github/workflows" / name).read_text())


def test_both_reusables_accept_only_one_image_and_all_trial_jobs_use_it():
    scenario, hallway = (workflow(name) for name in ("scenario.yml", "walk-hallway.yml"))
    for document in (scenario, hallway):
        inputs = document[True]["workflow_call"]["inputs"]
        assert [name for name in inputs if name.endswith("-image")] == ["livingproof-image"]
        assert inputs["livingproof-image"]["required"] is True
    assert (
        hallway["jobs"]["scenario"]["with"]["livingproof-image"]
        == "${{ inputs.livingproof-image }}"
    )
    for job in ("check", "evidence", "verify", "media", "report", "comment"):
        assert (
            scenario["jobs"][job]["container"]["image"]
            == "${{ needs.plan.outputs.livingproof-image }}"
        )
    assert scenario["jobs"]["verify"]["env"]["LIVINGPROOF_TRIAL_RUNTIME"] == "1"
    assert scenario["jobs"]["evidence"]["env"]["LIVINGPROOF_TRIAL_RUNTIME"] == "1"


def test_image_version_is_independent_of_the_installed_versions():
    ref = f"ghcr.io/living-proof-labs/livingproof:2.9.0-development@sha256:{'a' * 64}"
    assert runtime.image_ref(ref) == ref
    assert runtime.runtime_packages(
        [("verifier", "6.4.22"), ("reporter", "5.1.0")],
        {"livingproof-verifier": "6.4.22", "livingproof-capability-report": "5.1.0"}.__getitem__,
    ) == {"livingproof-verifier": "6.4.22", "livingproof-capability-report": "5.1.0"}


@pytest.mark.parametrize("name", ["another/image", "ghcr.io/living-proof-labs/capability-verifier"])
def test_wrong_registry_name_is_refused(name):
    with pytest.raises(ValueError, match="Living Proof development tag plus SHA-256 digest"):
        runtime.image_ref(f"{name}:2.9.0-development@sha256:{'a' * 64}")


def test_unpinned_and_empty_images_are_refused():
    for ref in (
        "",
        "ghcr.io/living-proof-labs/livingproof:2.9.0-development",
        f"ghcr.io/living-proof-labs/livingproof:2.9.0@sha256:{'a' * 64}",
    ):
        with pytest.raises(ValueError):
            runtime.image_ref(ref)


def test_an_image_with_the_wrong_runner_or_missing_package_is_refused():
    with pytest.raises(ValueError, match="has livingproof-sim-mujoco 3.10.31.*locks 3.9.33"):
        runtime.runtime_packages([("runner", "3.9.33")], lambda _: "3.10.31")

    def missing(name):
        raise importlib.metadata.PackageNotFoundError(name)

    with pytest.raises(ValueError, match="livingproof-verifier is missing"):
        runtime.runtime_packages([("verifier", "6.4.22")], missing)


def test_normalizing_the_generated_lock_does_not_rewrite_release_provenance(tmp_path):
    doc = {
        "releases": {
            "verifier": {"tag": "v6.4.22", "commit": "1" * 40, "image": "old", "digest": "old"},
            "reporter": {"tag": "v5.1.0", "commit": "2" * 40, "image": "old", "digest": "old"},
            "runner": {"tag": "v3.10.31", "commit": "3" * 40},
        }
    }
    lock = tmp_path / "verification.lock.json"
    lock.write_text(json.dumps(doc))
    runtime.strip_legacy_images(lock)
    assert json.loads(lock.read_text()) == {
        "releases": {
            role: {key: value for key, value in release.items() if key not in {"image", "digest"}}
            for role, release in doc["releases"].items()
        }
    }


def test_real_workflow_plan_accepts_shared_image_without_touching_the_source_pin(tmp_path):
    from capability_verifier import definition

    lock = tmp_path / "verification.lock.json"
    commit = "a" * 40
    lock.write_text(
        json.dumps(
            {
                "configurations": [{"name": "stock"}],
                "releases": {
                    "verifier": {
                        "tag": "v6.4.22",
                        "commit": commit,
                        "image": "old",
                        "digest": "old",
                    },
                    "reporter": {"tag": "v5.1.0", "image": "old", "digest": "old"},
                },
            }
        )
    )
    ref = f"ghcr.io/living-proof-labs/livingproof:2.9.0-development@sha256:{'b' * 64}"
    outputs = definition.sh(
        definition.step((ROOT / ".github/workflows/scenario.yml").read_text(), "Refs from"),
        tmp_path,
        {
            "ONLY": "",
            "EVIDENCE_SOURCE": "robot",
            "LIVINGPROOF_TRIAL_RUNTIME": "1",
            "LIVINGPROOF_IMAGE": ref,
            "RESOLVED_VERIFIER_COMMIT": commit,
            "RESOLVED_PINS_SCRIPT": str(ROOT / ".github/scripts/apply_resolved_pins.sh"),
        },
        tmp_path / "output",
    )
    assert outputs["livingproof-image"] == ref
    assert outputs["verifier-commit"] == commit
    assert outputs["verifier-version"] == "6.4.22"
    assert outputs["reporter-version"] == "5.1.0"
    assert "image" not in json.loads(lock.read_text())["releases"]["verifier"]
