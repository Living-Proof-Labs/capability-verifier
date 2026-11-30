# SPDX-License-Identifier: Apache-2.0
"""The merge queue must see exactly one Repository verification gate per queue commit.

Living-Proof-Labs/.github#219: a push trigger that matches `gh-readonly-queue/**` starts a
second gate on the queue's own branch push. The queue then tries to merge while that
second gate is still running, and the attempt fails with branch_protection_failure. That
dropped robot-capability-specs PR 127 (merge_group gate 141840011617 succeeded, push gate
141840277188 still in progress at the merge attempt). This repo had the same `push: '**'`
trigger, e.g. queue branch push run 46421184744 for PR 331.
"""

import re
from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github/workflows"
QUEUE_REF = "gh-readonly-queue/main/pr-331-6011a50414a7aeef63ff1ed3c9c383"


def _glob(pattern, ref):
    """GitHub branch filter glob: `**` matches anything, `*` anything but `/`."""
    rx = re.escape(pattern).replace(r"\*\*", "\0").replace(r"\*", "[^/]*").replace("\0", ".*")
    return re.fullmatch(rx, ref) is not None


def push_runs_for(push, ref):
    """Whether a push to `ref` triggers the workflow. The last matching pattern wins."""
    if push is None:
        return True
    if "branches-ignore" in push:
        return not any(_glob(p, ref) for p in push["branches-ignore"])
    if "branches" not in push:
        return "tags" not in push
    runs = False
    for pattern in push["branches"]:
        if pattern.startswith("!"):
            if _glob(pattern[1:], ref):
                runs = False
        elif _glob(pattern, ref):
            runs = True
    return runs


def _triggers(path):
    on = yaml.safe_load(path.read_text())[True]  # PyYAML reads the bare `on` key as True.
    return {on: None} if isinstance(on, str) else on


@pytest.mark.parametrize("path", sorted(WORKFLOWS.glob("*.yml")), ids=lambda p: p.name)
def test_no_push_trigger_matches_a_merge_queue_branch(path):
    on = _triggers(path)
    if "push" in on:
        assert not push_runs_for(on["push"], QUEUE_REF), (
            f"{path.name} runs on the merge queue's branch push; "
            "add '!gh-readonly-queue/**' so only merge_group verifies the queue commit"
        )


def test_verify_runs_for_prs_merge_queue_and_only_main_pushes():
    on = _triggers(WORKFLOWS / "verify.yml")
    assert on["merge_group"] == {"types": ["checks_requested"]}
    assert "pull_request" in on
    assert on["push"] == {"branches": ["main"]}
    assert push_runs_for(on["push"], "main")
    for ref in ("fix/329-unmatched-failed-changes", "renovate/node-24.x", QUEUE_REF):
        assert not push_runs_for(on["push"], ref), ref


@pytest.mark.parametrize(
    ("push", "ref", "expected"),
    [
        ({"branches": ["**"]}, QUEUE_REF, True),
        ({"branches": ["**", "!gh-readonly-queue/**"]}, QUEUE_REF, False),
        ({"branches": ["**", "!gh-readonly-queue/**"]}, "main", True),
        ({"branches": ["main"]}, QUEUE_REF, False),
        ({"branches-ignore": ["gh-readonly-queue/**"]}, QUEUE_REF, False),
        (None, QUEUE_REF, True),
        ({"tags": ["v*"]}, QUEUE_REF, False),
    ],
)
def test_branch_filter_matcher(push, ref, expected):
    assert push_runs_for(push, ref) is expected
