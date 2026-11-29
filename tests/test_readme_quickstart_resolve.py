# SPDX-License-Identifier: Apache-2.0
"""Run the README Quickstart's tag-resolve step and check where the README sends readers (#301).

``test_readme_quickstart.py`` checks what the Quickstart says. These tests run its
``tag=$(git ls-remote ...)`` step:

* Offline: against a local repository with tags that sort wrongly as plain text
  (v1.9.0 / v1.10.0, v4.2.1 / v4.2.10) and one annotated tag. This checks that the
  step picks the highest version and never returns a peeled ``^{}`` ref.
* Network (``LIVINGPROOF_NETWORK=1``, like the repository's other network checks):
  * Against GitHub, the step returns the highest plain vX.Y.Z tag, and every tag is
    plain, so ``-v:refname`` never meets a prerelease suffix.
  * The tag is the latest published release, so the clone and the report link agree.
  * That release carries the assets the README lists, and its run passed ``task demo``
    on the tag's commit.
  * Every README link answers 200.

Set GH_TOKEN or GITHUB_TOKEN to avoid the anonymous GitHub API limit.

Proposed by Vera in the capability-verifier#302 review.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.request
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
QUICKSTART = README.split("## Quickstart", 1)[1].split("\n## ", 1)[0]
REPO_URL = "https://github.com/Living-Proof-Labs/capability-verifier.git"
API = "https://api.github.com/repos/Living-Proof-Labs/capability-verifier"
PLAIN = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
network = pytest.mark.skipif(
    os.environ.get("LIVINGPROOF_NETWORK") != "1",
    reason="set LIVINGPROOF_NETWORK=1 to resolve the published tags, release and links",
)


def _resolve_step() -> str:
    """The Quickstart's ``tag=$(...)`` assignment, verbatim."""
    (block,) = [
        b for b in re.findall(r"```sh\n(.*?)```", QUICKSTART, re.DOTALL) if "git clone" in b
    ]
    step = block.split("\ngit clone", 1)[0]
    assert step.startswith("tag=$(git ls-remote ") and REPO_URL in step
    return step


def _run_resolve(url: str) -> str:
    script = _resolve_step().replace(REPO_URL, url) + '\nprintf "%s" "$tag"\n'
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_CONFIG")}
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["HOME"] = os.environ.get("HOME", "/tmp")
    return subprocess.run(
        ["bash", "-c", script], check=True, capture_output=True, text=True, env=env
    ).stdout


def _get(url: str, accept: str = "*/*") -> tuple[int, str, bytes]:
    headers = {"User-Agent": "capability-verifier-readme-check", "Accept": accept}
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token and url.startswith("https://api.github.com/"):
        # Optional: anonymous API calls share a small hourly limit per address.
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.status, response.geturl(), response.read()


def _api(path: str):
    return json.loads(_get(f"{API}/{path}", "application/vnd.github+json")[2])


def test_the_resolve_step_picks_the_highest_version_and_never_a_peeled_ref(tmp_path):
    repo = tmp_path / "tags"
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-C", str(repo)]
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "c"], check=True)
    for tag in ["v1.9.0", "v1.10.0", "v4.2.1", "v4.2.10", "v10.0.0", "other-v99"]:
        subprocess.run([*git, "tag", tag], check=True)
    assert _run_resolve(str(repo)) == "v10.0.0"
    subprocess.run([*git, "tag", "-a", "v10.0.1", "-m", "annotated"], check=True)
    assert _run_resolve(str(repo)) == "v10.0.1"


@network
def test_the_resolve_step_returns_the_highest_plain_tag_and_every_tag_is_plain():
    remote = subprocess.run(
        ["git", "ls-remote", "--tags", "--refs", REPO_URL, "v*"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    tags = [line.split("\trefs/tags/", 1)[1] for line in remote.splitlines()]
    assert tags, "no release tags found"
    assert not [t for t in tags if not PLAIN.match(t)], "a non-vX.Y.Z tag can sort first"
    highest = max(tags, key=lambda t: tuple(int(p) for p in PLAIN.match(t).groups()))
    assert _run_resolve(REPO_URL) == highest


# A release takes about 40 minutes from tag to publish: the release job pushes the tag and a
# draft, and release-reports publishes it at the end of the same run. In that window the
# newest tag is ahead of the latest published release, which is not drift. Past this bound,
# or once that run has finished without publishing, it is (the v1.16.0 case, #303/#304).
RELEASE_WINDOW = timedelta(hours=2)
VERIFY_RUNS = "actions/workflows/verify.yml/runs?event=push&branch=main&per_page=20&head_sha="


def _published_release_to_check(tag: str, api, now: datetime) -> tuple[dict, str | None]:
    """The published release the README's links should match, and a note when it isn't ``tag``.

    ``tag`` is what the Quickstart resolves. If its release is published, check that one. If
    not, pass on the previous published release only while ``tag``'s own release run on main
    is still going and started within RELEASE_WINDOW; otherwise the README sends readers to a
    tag with no published release, and that fails.
    """
    release = api("releases/latest")
    if release["tag_name"] == tag:
        return release, None
    drift = (
        f"the Quickstart clones {tag} but the latest published release is "
        f"{release['tag_name']}; its report link would show a different release"
    )
    commit = api(f"commits/{tag}")["sha"]
    runs = [
        run
        for run in api(VERIFY_RUNS + commit)["workflow_runs"]
        if (run["name"], run["event"], run["head_branch"], run["head_sha"])
        == ("Verify and release", "push", "main", commit)
    ]
    assert runs, f"{drift}, and no Verify and release run on main built {commit}"
    run = max(runs, key=lambda r: (r["run_started_at"], r["id"]))
    started = datetime.fromisoformat(run["run_started_at"].replace("Z", "+00:00"))
    if run["status"] == "completed":
        # release-reports publishes inside the run, so a finished run has published or failed.
        # Look once more in case it published between the two reads.
        release = api("releases/latest")
        assert release["tag_name"] == tag, (
            f"{drift}: run {run['id']} finished ({run['conclusion']}) without publishing {tag}"
        )
        return release, None
    assert now - started <= RELEASE_WINDOW, (
        f"{drift}: run {run['id']} has been {run['status']} since {run['run_started_at']}, "
        f"longer than {RELEASE_WINDOW}"
    )
    version = _version(tag)
    assert _version(release["tag_name"]) < version, drift
    return release, (
        f"{tag} is still being released by run {run['id']} ({run['status']}, started "
        f"{run['run_started_at']}); checking the previous published release "
        f"{release['tag_name']} instead"
    )


def _version(tag: str) -> tuple[int, ...]:
    match = PLAIN.match(tag)
    assert match, f"{tag} is not a plain vX.Y.Z tag"
    return tuple(int(p) for p in match.groups())


@network
def test_the_resolved_tag_is_the_latest_published_release_whose_run_passed_task_demo():
    release, note = _published_release_to_check(
        _run_resolve(REPO_URL), _api, datetime.now(timezone.utc)
    )
    if note:
        warnings.warn(note, stacklevel=1)
    tag = release["tag_name"]
    names = {asset["name"] for asset in release["assets"]}
    for name in [
        "report.html",
        "report.json",
        "report.txt",
        "report.csv",
        "SHA256SUMS",
        "CATALOG.md",
    ]:
        assert name in names, f"{tag} is missing {name}"
    runs = {
        m.group(1)
        for n in names
        if (m := re.search(rf"^capability-verifier-{re.escape(tag)}-.*-(\d+)-\d+\.zip$", n))
    }
    assert len(runs) == 1, f"expected one run id in {tag}'s bundle names, got {runs}"
    run = _api(f"actions/runs/{runs.pop()}")
    commit = _api(f"commits/{tag}")["sha"]
    assert (run["name"], run["event"], run["head_branch"]) == ("Verify and release", "push", "main")
    assert run["head_sha"] == commit
    jobs = _api(f"actions/runs/{run['id']}/jobs?per_page=100")["jobs"]
    (verify,) = [job for job in jobs if job["name"] == "verify"]
    steps = {step["name"]: step["conclusion"] for step in verify["steps"]}
    assert steps.get("Run task demo") == "success"


NOW = datetime(2026, 11, 30, 6, 0, tzinfo=timezone.utc)
SHA = "a" * 40


def _fake_api(latest, run=None, latest_after=None):
    """Mocked GitHub API: releases/latest, commits/<tag> and the tag commit's runs."""
    reads = iter([latest, latest_after or latest])

    def api(path):
        if path == "releases/latest":
            return {"tag_name": next(reads), "assets": []}
        if path.startswith("commits/"):
            return {"sha": SHA}
        if path == VERIFY_RUNS + SHA:
            return {"workflow_runs": [run] if run else []}
        raise AssertionError(f"unexpected request {path}")

    return api


def _run(status, conclusion=None, started=NOW - timedelta(minutes=20)):
    return {
        "id": 7,
        "name": "Verify and release",
        "event": "push",
        "head_branch": "main",
        "head_sha": SHA,
        "status": status,
        "conclusion": conclusion,
        "run_started_at": started.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def test_a_published_matching_release_is_checked_directly():
    release, note = _published_release_to_check("v4.2.2", _fake_api("v4.2.2"), NOW)
    assert (release["tag_name"], note) == ("v4.2.2", None)


@pytest.mark.parametrize("status", ["in_progress", "queued"])
def test_a_draft_within_the_window_checks_the_previous_published_release(status):
    release, note = _published_release_to_check("v4.2.2", _fake_api("v4.2.1", _run(status)), NOW)
    assert release["tag_name"] == "v4.2.1"
    assert "v4.2.2 is still being released by run 7" in note
    assert "checking the previous published release v4.2.1" in note


def test_a_draft_past_the_window_is_drift():
    late = _run("in_progress", started=NOW - RELEASE_WINDOW - timedelta(minutes=1))
    with pytest.raises(AssertionError, match="longer than 2:00:00"):
        _published_release_to_check("v4.2.2", _fake_api("v4.2.1", late), NOW)


@pytest.mark.parametrize("conclusion", ["failure", "cancelled", "success"])
def test_a_finished_run_that_did_not_publish_is_drift(conclusion):
    with pytest.raises(AssertionError, match=f"finished \\({conclusion}\\) without publishing"):
        _published_release_to_check(
            "v4.2.2", _fake_api("v4.2.1", _run("completed", conclusion)), NOW
        )


def test_a_run_that_published_between_the_reads_passes():
    api = _fake_api("v4.2.1", _run("completed", "success"), latest_after="v4.2.2")
    release, note = _published_release_to_check("v4.2.2", api, NOW)
    assert (release["tag_name"], note) == ("v4.2.2", None)


def test_a_tag_with_no_release_run_on_main_is_drift():
    with pytest.raises(AssertionError, match="no Verify and release run on main built"):
        _published_release_to_check("v4.2.2", _fake_api("v4.2.1"), NOW)


def test_a_run_for_another_branch_or_commit_does_not_count():
    other = {**_run("in_progress"), "head_branch": "ci/x"}
    with pytest.raises(AssertionError, match="no Verify and release run on main built"):
        _published_release_to_check("v4.2.2", _fake_api("v4.2.1", other), NOW)


def test_a_published_but_mismatched_newer_release_is_drift():
    # The latest published release is ahead of the tag the Quickstart resolves.
    with pytest.raises(AssertionError, match="latest published release is v4.3.0"):
        _published_release_to_check("v4.2.2", _fake_api("v4.3.0", _run("in_progress")), NOW)


@network
def test_every_readme_link_answers_200():
    links = sorted(set(re.findall(r"https?://[^\s)>\"`']+", README)))
    assert links
    failed = []
    for link in links:
        try:
            status = _get(link)[0]
        except Exception as error:  # noqa: BLE001 - report every broken link at once
            status = repr(error)
        if status != 200:
            failed.append(f"{link}: {status}")
    assert not failed, failed
