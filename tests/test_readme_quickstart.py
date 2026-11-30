# SPDX-License-Identifier: Apache-2.0
"""The README Quickstart follows a path CI runs against the current release (#301).

It used to clone v1.0.1, three majors back, and no workflow ran that tag's demo. Now it
resolves the latest release tag, and every published release passed ``task demo`` in its
own Verify and release run, because publishing waits for the verify job.
"""

import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
QUICKSTART = README.split("## Quickstart", 1)[1].split("\n## ", 1)[0]
WORKFLOW = yaml.safe_load((ROOT / ".github" / "workflows" / "verify.yml").read_text())


def _shell_blocks(text):
    return re.findall(r"```sh\n(.*?)```", text, re.DOTALL)


def test_the_quickstart_never_clones_a_fixed_old_release():
    assert "--branch v1.0.1" not in QUICKSTART
    assert not re.search(r"git clone --branch v\d+\.\d+\.\d+ ", QUICKSTART)


def test_the_quickstart_resolves_the_latest_release_tag_and_clones_it():
    (block,) = [b for b in _shell_blocks(QUICKSTART) if "git clone" in b]
    assert "git ls-remote --tags --refs --sort=-v:refname" in block
    assert "https://github.com/Living-Proof-Labs/capability-verifier.git 'v*'" in block
    assert (
        'git clone --branch "$tag" https://github.com/Living-Proof-Labs/capability-verifier.git'
        in block
    )
    assert block.rstrip().endswith("task demo")


def test_the_report_link_is_the_latest_release_not_an_old_run():
    assert "runs/120847135184" not in QUICKSTART
    assert "actions/runs/40085341763" not in QUICKSTART
    assert "v1.0.1 test report" not in QUICKSTART
    assert (
        "(https://github.com/Living-Proof-Labs/capability-verifier/releases/latest)" in QUICKSTART
    )


def test_every_published_release_ran_task_demo_in_its_own_run():
    """The README's claim: publishing a release waits for the verify job, which runs task demo."""
    jobs = WORKFLOW["jobs"]
    assert "task demo" in [step.get("run") for step in jobs["verify"]["steps"]]
    assert "verify" in jobs["release"]["needs"]
    publish = jobs["release-reports"]
    assert "verify" in publish["needs"]
    assert "needs.verify.result == 'success'" in publish["if"]
    assert any(
        str(step.get("uses", "")).startswith(
            "Living-Proof-Labs/collaboration-guidelines/.github/actions/publish-draft-release@"
        )
        for step in publish["steps"]
    )
    assert "Verify and release" in QUICKSTART
    assert "task demo" in QUICKSTART


def test_the_quickstart_names_the_specs_release_the_demo_actually_fetches():
    tag = json.loads((ROOT / "specs.lock.json").read_text())["tag"]
    named = re.findall(r"robot-capability-specs (v\d+\.\d+\.\d+)", QUICKSTART)
    assert named == [tag]
    assert f"robot-capability-specs/tree/{tag}/specs/v1" in QUICKSTART
