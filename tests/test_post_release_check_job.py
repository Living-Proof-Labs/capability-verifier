# SPDX-License-Identifier: Apache-2.0
"""Every release is read back from the outside after it publishes and its manual deploys.

Verification checked the published assets against SHA256SUMS and BUNDLE-SHA256SUMS and the live
manual's build.json by hand after every release (issue 280). The post-release-check job calls the
shared action of the organization .github repository by a released tag, so a truncated or
re-uploaded asset, a skipped publish or a failed or stale Pages deploy cannot stay green.
"""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).parents[1]
JOBS = yaml.safe_load((ROOT / ".github/workflows/verify.yml").read_text())["jobs"]
JOB = JOBS["post-release-check"]


def condition():
    return " ".join(str(JOB["if"]).split())


def test_the_job_runs_after_the_publish_and_the_pages_deploy_on_every_release():
    assert set(JOB["needs"]) == {"release", "release-reports", "documentation-deploy"}
    assert condition().startswith("${{ !cancelled() && ")
    assert "github.event_name == 'push'" in condition()
    assert "github.ref == 'refs/heads/main'" in condition()
    assert "needs.release.outputs.draft-created == 'true'" in condition()


def test_a_skipped_or_failed_publish_or_deploy_fails_the_job():
    step = JOB["steps"][0]
    assert step["env"]["PUBLISH_RESULT"] == "${{ needs.release-reports.result }}"
    assert step["env"]["DEPLOY_RESULT"] == "${{ needs.documentation-deploy.result }}"
    for line in ('test "$PUBLISH_RESULT" = success', 'test "$DEPLOY_RESULT" = success'):
        assert line in step["run"]
    assert 'test "$COMMIT" = "$GITHUB_SHA"' in step["run"]


def test_the_job_is_read_only_and_never_ignores_a_failure():
    assert JOB["permissions"] == {"contents": "read"}
    assert "continue-on-error" not in JOB
    assert all("continue-on-error" not in step for step in JOB["steps"])
    assert "secrets." not in str(JOB)


def test_the_shared_action_checks_assets_and_the_live_manual_of_this_release():
    step = JOB["steps"][-1]
    assert re.fullmatch(
        r"Living-Proof-Labs/\.github/actions/post-release-check@v\d+\.\d+\.\d+", step["uses"]
    )
    options = step["with"]
    assert options["version"] == "${{ needs.release.outputs.version }}"
    assert options["commit"] == "${{ needs.release.outputs.commit }}"
    assert options["assets"] == "true"
    assert options["manual-url"] == "https://docs.livingprooflabs.com/capability-verifier/"
    expected = dict(line.split("=", 1) for line in options["expect"].splitlines() if line)
    assert expected == {
        "commit": "{commit}",
        "release_tag": "{tag}",
        "release_version": "{version}",
    }


def test_the_release_that_publishes_the_assets_is_the_one_checked():
    publish = JOBS["release-reports"]
    assert "release" in publish["needs"]
    assert JOBS["documentation-deploy"]["needs"] == ["release", "documentation-release"]
