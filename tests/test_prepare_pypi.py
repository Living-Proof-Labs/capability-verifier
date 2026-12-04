# SPDX-License-Identifier: Apache-2.0
"""Exercise the receiver boundary without publishing or consulting a registry."""

import hashlib
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "tools/prepare_pypi.py"
spec = importlib.util.spec_from_file_location("prepare_pypi", SCRIPT)
pypi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pypi)

TAG = "v1.12.11"
SHA = "a" * 40
RUN = "123"
ATTEMPT = "2"
ATTEMPT_PATH = f"actions/runs/{RUN}/attempts/{ATTEMPT}"
REPO_ID = "456"
PREFIX = "livingproof_verifier-1.12.11"


def release_fixture():
    success = {"status": "completed", "conclusion": "success"}
    run = {
        "id": 123,
        "run_attempt": 2,
        "path": pypi.SOURCE_WORKFLOW,
        "event": "push",
        "head_branch": "main",
        "head_sha": SHA,
        "head_repository": {"full_name": pypi.REPO, "id": 456},
    }
    step = {
        **success,
        "name": pypi.PUBLISH_STEP,
        "started_at": "2026-12-03T02:01:00Z",
        "completed_at": "2026-12-03T02:03:00Z",
    }
    jobs = [
        {
            **success,
            "id": index,
            "name": name,
            "head_sha": SHA,
            "run_id": 123,
            "run_attempt": 2,
            "steps": [step] if name == "release-reports" else [],
        }
        for index, name in enumerate(("package-release", "release-reports", "queue-pypi"), 1)
    ]
    release = {
        "tag_name": TAG,
        "immutable": True,
        "draft": False,
        "prerelease": False,
        "published_at": "2026-12-03T02:02:00Z",
    }
    return {
        ATTEMPT_PATH: run,
        f"{ATTEMPT_PATH}/jobs?per_page=100": {"jobs": jobs, "total_count": 3},
        f"releases/tags/{TAG}": release,
    }


def test_authenticate_exact_successful_protected_main_source():
    fixture = release_fixture()

    def git(operation, *args):
        if operation == "merge-base":
            assert args == ("--is-ancestor", SHA, "HEAD")
        elif operation == "rev-parse":
            assert f"{TAG}^{{commit}}" in args[-1]
            return SHA
        elif operation == "cat-file":
            assert args in (
                ("-e", f"{SHA}:{pypi.SOURCE_WORKFLOW}"),
                ("-e", f"{SHA}:{pypi.RECEIVER}"),
            )
        elif operation == "show":
            assert args == (f"{SHA}:{pypi.SOURCE_WORKFLOW}",)
            return "jobs:\n  queue-pypi:\n"
        else:
            pytest.fail(operation)

    assert (
        pypi.authenticate(TAG, SHA, RUN, ATTEMPT, REPO_ID, fixture.__getitem__, git)
        == fixture[f"releases/tags/{TAG}"]
    )


@pytest.mark.parametrize(
    ("record", "field", "value"),
    [
        ("run", "event", "workflow_dispatch"),
        ("run", "run_attempt", 1),
        ("run", "head_branch", "feature"),
        ("run", "path", ".github/workflows/docs.yml"),
        ("run", "head_sha", "b" * 40),
        ("run", "head_repository", {"full_name": "a/fork", "id": 456}),
        ("release", "immutable", False),
        ("release", "prerelease", True),
        ("release", "published_at", "2026-12-03T02:00:00Z"),
        ("job", "run_attempt", 1),
        ("job", "conclusion", "failure"),
        ("step", "conclusion", "failure"),
    ],
)
def test_authenticator_refuses_wrong_or_failed_release(record, field, value):
    fixture = release_fixture()
    jobs = fixture[f"{ATTEMPT_PATH}/jobs?per_page=100"]["jobs"]
    records = {
        "run": fixture[ATTEMPT_PATH],
        "release": fixture[f"releases/tags/{TAG}"],
        "job": jobs[2],
        "step": jobs[1]["steps"][0],
    }
    records[record][field] = value

    def git(operation, *_args):
        return {"rev-parse": SHA, "show": "jobs:\n  queue-pypi:\n"}.get(operation)

    with pytest.raises(ValueError):
        pypi.authenticate(TAG, SHA, RUN, ATTEMPT, REPO_ID, fixture.__getitem__, git)


def test_no_backfill_before_sender_enrollment():
    with pytest.raises(ValueError, match="predates"):
        pypi.authenticate(
            TAG,
            SHA,
            RUN,
            ATTEMPT,
            REPO_ID,
            lambda _path: pytest.fail("Predating commits must not query releases"),
            lambda operation, *_args: SHA if operation == "rev-parse" else "",
        )


def test_delayed_attempt_one_cannot_borrow_attempt_two_evidence():
    fixture = release_fixture()
    attempted = f"actions/runs/{RUN}/attempts/1"
    # The requested attempt exists, but the repository has since re-run it.
    # Even if its job listing accidentally contains successful attempt-two jobs,
    # the receiver must not query the latest run, a newer attempt, or the release.
    allowed = {
        attempted: {**fixture[ATTEMPT_PATH], "run_attempt": 1},
        f"{attempted}/jobs?per_page=100": fixture[f"{ATTEMPT_PATH}/jobs?per_page=100"],
    }
    requested = []

    def request(path):
        requested.append(path)
        return allowed[path]

    def git(operation, *_args):
        return {"rev-parse": SHA, "show": "jobs:\n  queue-pypi:\n"}.get(operation)

    with pytest.raises(ValueError, match="evidence for package-release"):
        pypi.authenticate(TAG, SHA, RUN, "1", REPO_ID, request, git)
    assert requested == list(allowed)


@pytest.mark.parametrize("attempt", ["", "0", "01", "-1", "1/2"])
def test_receiver_refuses_missing_or_noncanonical_attempt(attempt):
    def untouched(*_args):
        pytest.fail("Invalid requests must not read Git or GitHub")

    with pytest.raises(ValueError, match="Invalid release inputs"):
        pypi.authenticate(TAG, SHA, RUN, attempt, REPO_ID, untouched, untouched)


def test_workflow_handoff_requires_attempt_with_matching_dispatch_title():
    root = SCRIPT.parents[1]
    sender = (root / pypi.SOURCE_WORKFLOW).read_text().split("  queue-pypi:\n", 1)[1]
    receiver = (root / pypi.RECEIVER).read_text()
    assert "dispatch-pypi@61a505a45bce05f8b2ff05416040f26d46b27d00 # v9.16.0" in sender
    assert "source-event: push-attempt" in sender
    assert (
        "run-name: PyPI ${{ inputs.release_tag }} @ ${{ inputs.source_sha }} "
        "(${{ inputs.release_run_id }}:${{ inputs.release_run_attempt }})"
    ) in receiver
    assert (
        "release_run_attempt:\n"
        "        description: Exact attempt of the protected Verify run that published this release\n"
        "        type: string\n"
        "        required: true"
    ) in receiver
    assert "RELEASE_RUN_ATTEMPT: ${{ inputs.release_run_attempt }}" in receiver


def test_stage_exact_original_release_bytes_and_refuse_a_replaced_asset(tmp_path):
    wheel = f"{PREFIX}-py3-none-any.whl"
    sdist = f"{PREFIX}.tar.gz"
    # Structural handoff fixture only: no binary or package exists on any registry.
    originals = {
        "image-index.json": b"index",
        "release-image.json": b"record",
        wheel: b"wheel bytes",
        sdist: b"source archive bytes",
    }

    def digest(contents):
        return hashlib.sha256(contents).hexdigest()

    expected = "".join(f"{digest(contents)}  {name}\n" for name, contents in originals.items())
    originals["SHA256SUMS"] = expected.encode()
    release = {
        "assets": [
            {
                "name": name,
                "digest": f"sha256:{digest(contents)}",
                "size": len(contents),
                "state": "uploaded",
            }
            for name, contents in originals.items()
        ]
    }

    def download(*args):
        target = Path(args[args.index("--dir") + 1])
        for name, contents in originals.items():
            (target / name).write_bytes(contents)

    output = tmp_path / "upload"
    assert pypi.stage(TAG, release, tmp_path / "download", output, download) == "".join(
        f"{digest(originals[name])}  {name}\n" for name in (wheel, sdist)
    )
    assert {p.name: p.read_bytes() for p in output.iterdir()} == {
        name: originals[name] for name in (wheel, sdist)
    }
    originals[wheel] = b"tampered"
    refused = tmp_path / "refused"
    with pytest.raises(ValueError, match="digest differs"):
        pypi.stage(TAG, release, tmp_path / "another-download", refused, download)
    assert not refused.exists()


def test_empty_step_list_is_reread_only_for_the_selected_job():
    job = release_fixture()[f"{ATTEMPT_PATH}/jobs?per_page=100"]["jobs"][1]
    calls = []
    pauses = []

    def request(path):
        calls.append(path)
        return job

    assert pypi.publication_step({**job, "steps": []}, request, pauses.append) == job["steps"][0]
    assert calls == ["actions/jobs/2"] and pauses == [60]


@pytest.mark.parametrize(
    "change",
    [
        {"run_id": 124},
        {"run_attempt": 1},
        {"head_sha": "b" * 40},
        {"name": "queue-pypi"},
        {"id": 99},
        {"conclusion": "failure"},
        {"steps": None},
        {"steps": [None]},
        {"steps": [{"name": "wrong"}]},
        {"steps": [{"name": pypi.PUBLISH_STEP}] * 2},
    ],
)
def test_reread_refuses_changed_job_or_malformed_or_ambiguous_steps(change):
    job = release_fixture()[f"{ATTEMPT_PATH}/jobs?per_page=100"]["jobs"][1]
    waits = []
    with pytest.raises(ValueError):
        pypi.publication_step({**job, "steps": []}, lambda _: {**job, **change}, waits.append)
    assert waits == [60]


def test_permanent_empty_or_inaccessible_job_cannot_authorize_release():
    job = release_fixture()[f"{ATTEMPT_PATH}/jobs?per_page=100"]["jobs"][1]
    empty = {**job, "steps": []}
    waits = []
    with pytest.raises(ValueError, match="Timed out"):
        pypi.publication_step(empty, lambda _: empty, waits.append)
    assert waits == [60] * 30

    def denied(_):
        raise PermissionError("job inaccessible")

    with pytest.raises(PermissionError):
        pypi.publication_step(empty, denied, lambda _: None)


@pytest.mark.parametrize("finish", [True, False])
def test_observed_publisher_step_indexing_sequence(finish):
    job = release_fixture()[f"{ATTEMPT_PATH}/jobs?per_page=100"]["jobs"][1]
    success = job["steps"][0]
    pending = dict(success, status="pending", conclusion=None, started_at=None, completed_at=None)
    running = dict(pending, status="in_progress", started_at=success["started_at"])
    sequence = [pending] * 9 + [running] * 12
    if finish:
        sequence.append(success)
    requests = []

    def request(path):
        requests.append(path)
        return dict(job, steps=[sequence.pop(0) if sequence else running])

    waits = []
    empty = dict(job, steps=[])
    if finish:
        assert pypi.publication_step(empty, request, waits.append) == success
        assert len(waits) == 22
    else:
        with pytest.raises(ValueError, match="Timed out"):
            pypi.publication_step(empty, request, waits.append)
        assert len(waits) == 30
    assert waits == [60] * len(requests)
    assert set(requests) == {"actions/jobs/2"}


@pytest.mark.parametrize(
    "change",
    [
        {"status": "completed", "conclusion": "failure"},
        {"status": "in_progress", "started_at": "invalid"},
        {"status": "pending", "conclusion": "success"},
        {"status": "pending", "completed_at": "2026-12-03T02:03:00Z"},
        {"status": "unknown"},
        {"status": None},
    ],
)
def test_invalid_or_failed_step_refuses_before_another_read(change):
    job = release_fixture()[f"{ATTEMPT_PATH}/jobs?per_page=100"]["jobs"][1]
    step = dict(
        job["steps"][0], status="pending", conclusion=None, started_at=None, completed_at=None
    )
    step.update(change)
    with pytest.raises(ValueError):
        pypi.publication_step(dict(job, steps=[step]), pytest.fail, pytest.fail)
