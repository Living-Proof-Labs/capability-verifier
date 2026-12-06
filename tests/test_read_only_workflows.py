# SPDX-License-Identifier: Apache-2.0
"""The reusable verification workflows need only read permissions (#443).

GitHub makes a caller grant every permission a called workflow's jobs ask for, even for a
job its ``if:`` skips. A write permission in scenario.yml or walk-hallway.yml would force
every caller to grant it again. PR commenting was removed outright; reports deliver results.
"""

from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).parents[1] / ".github" / "workflows"
READ_ONLY = ("scenario.yml", "walk-hallway.yml")


def load(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def write_grants(workflow: dict) -> list[str]:
    """Every place in ``workflow`` that asks for a write permission."""
    found = []
    blocks = [("workflow", workflow.get("permissions"))]
    blocks += [(f"job {n}", j.get("permissions")) for n, j in workflow["jobs"].items()]
    for where, block in blocks:
        if block in ("write-all",) or (isinstance(block, str) and block != "read-all"):
            found.append(f"{where}: {block}")
        elif isinstance(block, dict):
            found += [f"{where}: {k}: {v}" for k, v in block.items() if v == "write"]
    return found


@pytest.mark.parametrize("name", READ_ONLY)
def test_reusable_verification_workflow_asks_for_no_write_permission(name):
    assert write_grants(load(name)) == []


@pytest.mark.parametrize(
    "workflow",
    [
        {
            "permissions": {"contents": "read"},
            "jobs": {"c": {"permissions": {"pull-requests": "write"}}},
        },
        {"permissions": "write-all", "jobs": {}},
        {"permissions": {"contents": "write"}, "jobs": {"c": {}}},
    ],
)
def test_a_write_permission_coming_back_is_found(workflow):
    assert write_grants(workflow)


@pytest.mark.parametrize("name", READ_ONLY)
def test_there_is_no_pr_comment_job_or_input(name):
    workflow = load(name)
    assert "comment" not in workflow["jobs"]
    assert "comment" not in workflow[True]["workflow_call"]["inputs"]
    for job in workflow["jobs"].values():
        assert "comment" not in (job.get("with") or {})


def test_the_read_only_caller_calls_both_workflows_with_read_permissions_only():
    caller = load("read-only-caller.yml")
    assert write_grants(caller) == []
    called = {job["uses"] for job in caller["jobs"].values()}
    assert called == {f"./.github/workflows/{name}" for name in READ_ONLY}
    for job in caller["jobs"].values():
        assert job["permissions"] == {"contents": "read"}
