# SPDX-License-Identifier: Apache-2.0
"""Authenticate an exact normal Verifier release and stage its original Python bytes."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

REPO = "Living-Proof-Labs/capability-verifier"
SOURCE_WORKFLOW = ".github/workflows/verify.yml"
RECEIVER = ".github/workflows/publish-pypi.yml"
PUBLISH_STEP = "Publish verified image metadata and verify public downloads"
BASE = "livingproof_verifier"
ID = re.compile(r"[1-9][0-9]{0,19}")
SHA = re.compile(r"[a-f0-9]{40}")
TAG = re.compile(r"v(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}")
STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


def require(value, message):
    if not value:
        raise ValueError(message)


def run(*args):
    return subprocess.check_output(args, text=True, timeout=30).strip()


def api(path):
    return json.loads(run("gh", "api", f"repos/{REPO}/{path}"))


def git(*args):
    return run("git", *args)


def one(items, name):
    selected = [item for item in items if item.get("name") == name]
    require(len(selected) == 1, f"Expected exact job, step or asset: {name}")
    return selected[0]


def successful(item):
    return item.get("status") == "completed" and item.get("conclusion") == "success"


def publication_step(job, request, pause):
    """Poll the exact successful job while its step records are still being indexed."""
    identity = ("id", "run_id", "run_attempt", "head_sha", "name", "status", "conclusion")
    job_id = job.get("id")
    require(type(job_id) is int and job_id > 0, "Invalid release-reports job ID")
    detail = job
    for read in range(31):
        require(
            isinstance(detail, dict) and all(detail.get(key) == job[key] for key in identity),
            "Publication job identity or result changed",
        )
        steps = detail.get("steps")
        require(isinstance(steps, list), "Invalid release-reports steps")
        if steps:
            require(all(isinstance(step, dict) for step in steps), "Malformed release-reports step")
            step = one(steps, PUBLISH_STEP)
            if step.get("status") == "completed":
                require(
                    successful(step), "Anonymous verification did not succeed with the publisher"
                )
                return step
            require(
                step.get("status") in ("pending", "in_progress")
                and "conclusion" in step
                and step["conclusion"] is None
                and "completed_at" in step
                and step["completed_at"] is None
                and "started_at" in step
                and (
                    (step["status"] == "pending" and step["started_at"] is None)
                    or (
                        step["status"] == "in_progress"
                        and isinstance(step["started_at"], str)
                        and STAMP.fullmatch(step["started_at"])
                    )
                ),
                "Invalid nonterminal publisher step evidence",
            )
        if read < 30:
            pause(60)
            detail = request(f"actions/jobs/{job_id}")
    raise ValueError("Timed out waiting for terminal publisher step evidence")


def authenticate(
    tag, source, producer, attempt, repository_id, request=api, command=git, pause=time.sleep
):
    require(
        len(tag) <= 64
        and tag != "v0.0.0"
        and TAG.fullmatch(tag)
        and SHA.fullmatch(source)
        and ID.fullmatch(producer)
        and ID.fullmatch(attempt)
        and ID.fullmatch(repository_id),
        "Invalid release inputs",
    )
    command("merge-base", "--is-ancestor", source, "HEAD")
    require(
        command("rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}") == source,
        "Tag is not at the exact protected source",
    )
    for path in (SOURCE_WORKFLOW, RECEIVER):
        command("cat-file", "-e", f"{source}:{path}")
    sender = command("show", f"{source}:{SOURCE_WORKFLOW}")
    require(
        re.search(r"^  queue-pypi:$", sender, re.MULTILINE),
        "Source predates automatic PyPI enrollment",
    )

    # A delayed dispatch must never adopt the current (possibly newer) run attempt.
    producer_attempt = f"actions/runs/{producer}/attempts/{attempt}"
    detail = request(producer_attempt)
    repo = detail.get("head_repository") or {}
    require(
        str(detail.get("id")) == producer
        and str(detail.get("run_attempt")) == attempt
        and detail.get("path") == SOURCE_WORKFLOW
        and detail.get("event") == "push"
        and detail.get("head_branch") == "main"
        and detail.get("head_sha") == source
        and repo.get("full_name") == REPO
        and str(repo.get("id")) == repository_id,
        "Expected the exact same-repository Verifier release push attempt",
    )

    # GitHub can start the receiver before the sender job's post steps are indexed.
    # Wait for that exact job only; a pending or failed Pages job is irrelevant.
    for i in range(10):
        record = request(f"{producer_attempt}/jobs?per_page=100")
        jobs = record["jobs"]
        require(len(jobs) == record["total_count"], "Incomplete Verifier release job record")
        matching = [job for job in jobs if job.get("name") == "queue-pypi"]
        require(len(matching) <= 1, "Expected one exact Verifier sender job")
        if matching and matching[0].get("status") == "completed":
            break
        if i < 9:
            pause(10)
    else:
        raise ValueError("Exact Verifier sender job has not reached terminal status")

    for name in ("package-release", "release-reports", "queue-pypi"):
        job = one(jobs, name)
        require(
            successful(job)
            and str(job.get("run_id")) == producer
            and str(job.get("run_attempt")) == attempt
            and job.get("head_sha") == source,
            f"Missing exact Verifier release evidence for {name}",
        )
    publication = publication_step(one(jobs, "release-reports"), request, pause)
    release = request(f"releases/tags/{tag}")
    timepoints = [
        publication.get("started_at") or "",
        release.get("published_at") or "",
        publication.get("completed_at") or "",
    ]
    require(
        release.get("tag_name") == tag
        and release.get("immutable") is True
        and release.get("draft") is False
        and release.get("prerelease") is False
        and all(STAMP.fullmatch(value) for value in timepoints)
        and timepoints[0] <= timepoints[1] <= timepoints[2],
        "Release was not published immutably during that exact successful step",
    )
    return release


def stage(tag, release, scratch, output, download=run):
    v = tag[1:]
    names = [f"{BASE}-{v}-py3-none-any.whl", f"{BASE}-{v}.tar.gz", "SHA256SUMS"]
    image_names = ["image-index.json", "release-image.json"]
    all_names = image_names + names
    entries = release["assets"]
    require(
        len(entries) == len(all_names) and {item.get("name") for item in entries} == set(all_names),
        "Expected the exact image metadata, distributions and checksum manifest",
    )
    scratch.mkdir()
    download(
        "gh",
        "release",
        "download",
        tag,
        "--repo",
        REPO,
        "--dir",
        str(scratch),
        *(arg for name in all_names for arg in ("--pattern", name)),
    )
    require(
        {f.name for f in scratch.iterdir()} == set(all_names), "Wrong downloaded release asset set"
    )
    hashes = {}
    for name in all_names:
        path = scratch / name
        item = one(entries, name)
        require(path.is_file() and not path.is_symlink(), "Expected a regular release file")
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        require(
            item.get("state") == "uploaded"
            and item.get("size") == len(data)
            and item.get("digest") == f"sha256:{digest}",
            f"Release asset digest differs: {name}",
        )
        hashes[name] = digest
    checksums = "".join(f"{hashes[name]}  {name}\n" for name in names[:-1])
    require(
        (scratch / "SHA256SUMS").read_bytes()
        == "".join(f"{hashes[name]}  {name}\n" for name in all_names[:-1]).encode("ascii"),
        "Original checksum manifest does not match both packages",
    )
    output.mkdir()
    for name in names[:-1]:
        shutil.copyfile(scratch / name, output / name)
    return checksums


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    env = os.environ
    require(env["GITHUB_REPOSITORY"] == REPO, "Unexpected repository")
    tag = env["RELEASE_TAG"]
    release = authenticate(
        tag,
        env["SOURCE_SHA"],
        env["RELEASE_RUN_ID"],
        env["RELEASE_RUN_ATTEMPT"],
        env["GITHUB_REPOSITORY_ID"],
    )
    hashes = stage(tag, release, args.scratch, args.output)
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as summary:
        summary.write(f"checksums<<PACKAGE_HASHES\n{hashes}PACKAGE_HASHES\n")


if __name__ == "__main__":
    try:
        main()
    except (
        KeyError,
        ValueError,
        OSError,
        subprocess.SubprocessError,
    ) as error:
        raise SystemExit(f"Verifier PyPI preparation refused: {error}") from error
