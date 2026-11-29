# SPDX-License-Identifier: Apache-2.0
"""CI runs every LIVINGPROOF_NETWORK test with the network on, and a skip fails it (#303).

No workflow set LIVINGPROOF_NETWORK, so every network check (pin tags, image digests, the
docs-brand lock, the evaluator tag) skipped in CI and only ran by hand. The Verify job now
runs ``task test:network``: tools/network_tests.py finds every test file that mentions
LIVINGPROOF_NETWORK, so a new network test is picked up without editing the workflow, runs
them with the network on, and fails when any of them is skipped or none ran.
"""

import importlib.util
import urllib.request
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[1]
KNOWN = {
    "tests/test_docs_brand_lock.py",
    "tests/test_evaluator_tag_remote.py",
    "tests/test_guidelines_pins.py",
    "tests/test_guidelines_preset_docs_brand.py",
    "tests/test_hallway_devcontainer_pin.py",
    "tests/test_hallway_python_base_review.py",
}


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def runner():
    return _load("network_tests", "tools/network_tests.py")


def test_every_file_that_mentions_the_switch_is_selected(runner):
    found = {path.relative_to(ROOT).as_posix() for path in runner.network_test_files(ROOT)}
    assert found >= KNOWN
    mentioned = {
        path.relative_to(ROOT).as_posix()
        for path in (ROOT / "tests").rglob("*.py")
        if "LIVINGPROOF_NETWORK" in path.read_text(encoding="utf-8")
    }
    assert found == mentioned
    assert "tests/test_network_tests_ci.py" in found


def test_the_run_sets_the_switch_and_fails_on_a_skip(runner):
    junit = """<?xml version="1.0"?><testsuites><testsuite tests="3">
    <testcase classname="tests.test_a" name="test_ok"/>
    <testcase classname="tests.test_a" name="test_skipped"><skipped message="set LIVINGPROOF_NETWORK=1"/></testcase>
    <testcase classname="tests.test_b" name="test_failed"><failure message="boom"/></testcase>
    </testsuite></testsuites>"""
    assert runner.skipped_cases(junit) == ["tests.test_a::test_skipped"]
    assert runner.ran_cases(junit) == 3
    assert runner.environment({"PATH": "/bin"})["LIVINGPROOF_NETWORK"] == "1"


SKIPPED_ONE = (
    '<testsuites><testsuite><testcase classname="c" name="n"><skipped/></testcase>'
    "</testsuite></testsuites>"
)


@pytest.mark.parametrize(
    ("junit", "problem"),
    [
        ('<testsuites><testsuite tests="0"/></testsuites>', "no network tests ran"),
        (SKIPPED_ONE, "skipped with the network on: c::n"),
    ],
)
def test_no_run_or_a_skip_is_a_problem(runner, junit, problem):
    assert problem in runner.problems(junit)


def test_a_clean_run_has_no_problems(runner):
    junit = '<testsuites><testsuite><testcase classname="c" name="n"/></testsuite></testsuites>'
    assert runner.problems(junit) == []


def test_the_verify_job_runs_the_network_tests_with_a_read_token():
    doc = yaml.load((ROOT / ".github/workflows/verify.yml").read_text(), Loader=yaml.BaseLoader)
    steps = doc["jobs"]["verify"]["steps"]
    (step,) = [s for s in steps if s.get("run") == "task test:network"]
    assert step["env"] == {"GITHUB_TOKEN": "${{ github.token }}"}
    assert "continue-on-error" not in step
    assert "if" not in step
    release = doc["jobs"]["release"]["needs"]
    assert "verify" in release


def test_the_tasks_run_the_runner_in_the_prepared_runtime():
    host = yaml.safe_load((ROOT / "Taskfile.yml").read_text())["tasks"]["test:network"]
    assert "docker compose run --build --rm verifier test:network" in host["cmds"]
    runtime = yaml.safe_load((ROOT / "Taskfile.runtime.yml").read_text())["tasks"]
    assert runtime["test:network"]["cmds"] == [
        "uv run --locked --no-sync python tools/network_tests.py"
    ]
    compose = yaml.safe_load((ROOT / "compose.yml").read_text())
    assert compose["services"]["verifier"]["environment"]["GITHUB_TOKEN"] == "${GITHUB_TOKEN:-}"


def test_the_registry_token_is_not_sent_to_the_blob_redirect_host():
    """Docker Hub answers a blob with a 307 to S3, which refuses a forwarded Bearer token (400)."""
    base = _load("hallway_python_base_review", "tests/test_hallway_python_base_review.py")
    handler = base.SameHostAuthRedirect()
    request = urllib.request.Request(
        "https://registry-1.docker.io/v2/library/python/blobs/sha256:00",
        headers={"Authorization": "Bearer t", "Accept": "x"},
    )
    moved = handler.redirect_request(
        request, None, 307, "Temporary Redirect", {}, "https://s3.example.com/blob?sig=1"
    )
    assert moved is not None
    assert "Authorization" not in moved.headers and moved.get_header("Authorization") is None
    same = handler.redirect_request(
        request, None, 307, "Temporary Redirect", {}, "https://registry-1.docker.io/v2/other"
    )
    assert same.get_header("Authorization") == "Bearer t"
