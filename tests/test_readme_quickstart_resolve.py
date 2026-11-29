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


@network
def test_the_resolved_tag_is_the_latest_published_release_whose_run_passed_task_demo():
    tag = _run_resolve(REPO_URL)
    release = _api("releases/latest")
    assert release["tag_name"] == tag, (
        f"the Quickstart clones {tag} but the latest published release is "
        f"{release['tag_name']}; its report link would show a different release"
    )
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
