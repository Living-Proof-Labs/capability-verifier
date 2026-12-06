# SPDX-License-Identifier: Apache-2.0
"""The focused image consumer must not use network installs or process refused results."""

import json
import os
import platform
import subprocess
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools/smoke_livingproof_image.sh"
WORKFLOW = ROOT / ".github/workflows/livingproof-image-consumer.yml"
ARCH = {"x86_64": "amd64", "aarch64": "arm64"}[platform.machine()]
REF = (
    "ghcr.io/living-proof-labs/livingproof:2.2.10"
    "@sha256:758979daf94f5ba4afec8fabaf89db4a30ee4982627ae2403ad1e17e9d0c2e4d"
)
ACCEPTED = {"none": None, "pass": "PASS", "fail": "FAIL"}
REFUSED = {"missing", "refused", "error", "dependency", "wrong-reference"}
DOCKER = r"""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
with Path(os.environ["FAKE_DOCKER_LOG"]).open("a") as log:
    log.write(json.dumps(args) + "\n")
if args[0] == "pull":
    sys.exit(0)
if args[:2] == ["image", "inspect"]:
    print("linux/" + os.environ["FAKE_ARCH"])
    sys.exit(0)
assert args[0] == "run"
if "--entrypoint" in args:
    print(json.dumps({"machine": os.environ["FAKE_MACHINE"]}))
    sys.exit(0)
assert args[args.index("capability"):args.index("capability")+3] == ["capability","report","render"]
mount = next(a for a in args if a.endswith(":/out:rw"))
file = Path(mount.split(":")[0]) / Path(args[args.index("-o")+1]).name
if file.suffix == ".html":
    file.write_text("<html><body>fixture</body></html>")
else:
    grade = {"none":None,"pass":"PASS","fail":"FAIL"}[file.stem]
    if os.environ.get("FAKE_BAD_GRADE") and file.stem == "pass":
        grade = "FAIL"
    file.write_text(json.dumps({"summaries":[{"grade":grade}]}))
"""


def test_workflow_is_targeted_and_read_only():
    workflow = yaml.load(WORKFLOW.read_text(), Loader=yaml.BaseLoader)
    assert set(workflow["on"]) == {"pull_request", "push"}
    assert workflow["on"]["push"]["branches"] == ["main"]
    assert workflow["on"]["pull_request"]["paths"] == workflow["on"]["push"]["paths"]
    assert workflow["permissions"] == {"contents": "read"}
    assert set(workflow["jobs"]) == {"fixture", "render"}
    fixture, render = (workflow["jobs"][k] for k in ("fixture", "render"))
    assert render["needs"] == "fixture"
    assert not any("permissions" in job for job in (fixture, render))
    assert [row["arch"] for row in render["strategy"]["matrix"]["include"]] == ["amd64", "arm64"]
    assert "${{ needs.fixture.outputs.artifact-id }}" == render["steps"][1]["with"]["artifact-ids"]
    assert (
        'tools/consumer_smoke.py "$RUNNER_TEMP/livingproof-image-fixtures"'
        in fixture["steps"][3]["run"]
    )
    assert fixture["steps"][4]["with"]["path"] == ("${{ runner.temp }}/livingproof-image-fixtures/")
    assert render["steps"][1]["with"]["path"] == "${{ runner.temp }}/livingproof-image-fixtures"
    assert '"$RUNNER_TEMP/livingproof-image-fixtures"' in render["steps"][2]["run"]
    assert '"$RUNNER_TEMP/livingproof-image-results"' in render["steps"][2]["run"]
    assert render["steps"][3]["with"]["path"] == "${{ runner.temp }}/livingproof-image-results/"
    assert "--no-dev" in fixture["steps"][3]["run"]
    assert not any(
        label in WORKFLOW.read_text()
        for label in ("task verify", "packages: write", "id-token:", "pull_request_target")
    )


@pytest.fixture
def input_data(tmp_path):
    root = tmp_path / "fixtures"
    root.mkdir()
    for mode in ACCEPTED:
        path = root / mode / "bundle"
        path.mkdir(parents=True)
        (path / "manifest.json").write_text("{}")
    (root / "results.json").write_text(
        json.dumps(
            {
                **{(value or "none"): {"grade": value} for value in ACCEPTED.values()},
                **{key: {"refused": "fixture", "output_exists": False} for key in REFUSED},
            }
        )
    )
    binaries = tmp_path / "bin"
    binaries.mkdir()
    mock = binaries / "docker"
    mock.write_text(DOCKER)
    mock.chmod(0o700)
    log = tmp_path / "calls.jsonl"
    env = {
        **os.environ,
        "PATH": f"{binaries}:{os.environ['PATH']}",
        "FAKE_DOCKER_LOG": str(log),
        "FAKE_ARCH": ARCH,
        "FAKE_MACHINE": platform.machine(),
    }
    return root, tmp_path / "output", log, env


def run(input_data):
    source, output, _, env = input_data
    return subprocess.run(
        ["bash", str(SCRIPT), ARCH, str(source), str(output)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_native_consumer_runs_only_the_pinned_read_only_offline_image(input_data):
    _, output, log, _ = input_data
    result = run(input_data)
    assert result.returncode == 0, result.stderr
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert calls[0] == ["pull", "--platform", f"linux/{ARCH}", REF]
    assert calls[1][:3] == ["image", "inspect", REF]
    assert len(calls[2:]) == 7  # Metadata once; JSON and HTML for each of three outcomes.
    for call in calls[2:]:
        assert call[0] == "run" and REF in call and "--read-only" in call
        assert call[call.index("--network") + 1] == "none"
        assert call[call.index("--pull") + 1] == "never"
        assert not {"pip", "uv", "install"} & set(call)
    runtime = json.loads((output / "runtime.json").read_text())
    assert runtime["image"] == REF


@pytest.mark.parametrize("fault", ["rendered-grade", "image-architecture", "refused-bundle"])
def test_refuses_regressions(input_data, fault):
    source, _, log, env = input_data
    if fault == "rendered-grade":
        env["FAKE_BAD_GRADE"] = "1"
    elif fault == "image-architecture":
        env["FAKE_ARCH"] = "s390x"
    else:
        (source / "wrong-reference").mkdir()
    result = run(input_data)
    assert result.returncode != 0
    if fault == "refused-bundle":
        assert not log.exists()
    elif fault == "image-architecture":
        assert len(log.read_text().splitlines()) == 2


def test_fixture_generation_preserves_checkout_fixtures(tmp_path):
    workflow = yaml.load(WORKFLOW.read_text(), Loader=yaml.BaseLoader)
    command = workflow["jobs"]["fixture"]["steps"][3]["run"]
    checkout = tmp_path / "checkout"
    stock = checkout / "fixtures"
    stock.mkdir(parents=True)
    (stock / "retained.txt").write_text("stock repository file")
    runner_temp = tmp_path / "runner temp"
    runner_temp.mkdir()
    binaries = tmp_path / "bin"
    binaries.mkdir()
    for name, body in {
        "git": "printf '%040d\n' 1",
        "python": 'test "$1" = tools/uv_release_retry.py',
        "uv": (
            'test "$1" = run; test "$5" = python; '
            'test "$6" = tools/consumer_smoke.py; '
            'test "$7" = "$RUNNER_TEMP/livingproof-image-fixtures"; mkdir -- "$7"'
        ),
    }.items():
        executable = binaries / name
        executable.write_text(f"#!/bin/sh\nset -eu\n{body}\n")
        executable.chmod(0o700)
    result = subprocess.run(
        ["bash", "-ec", command],
        cwd=checkout,
        env={
            **os.environ,
            "PATH": f"{binaries}:{os.environ['PATH']}",
            "RUNNER_TEMP": str(runner_temp),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert list(stock.iterdir()) == [stock / "retained.txt"]
    assert (stock / "retained.txt").read_text() == "stock repository file"
    assert list(runner_temp.iterdir()) == [runner_temp / "livingproof-image-fixtures"]


def test_artifact_id_archive_round_trips_into_renderer(tmp_path, input_data):
    workflow = yaml.load(WORKFLOW.read_text(), Loader=yaml.BaseLoader)
    upload = workflow["jobs"]["fixture"]["steps"][4]["with"]
    download = workflow["jobs"]["render"]["steps"][1]["with"]
    source, output, log, env = input_data
    artifact_name = upload["name"].replace("${{ github.run_attempt }}", "1")
    zip_path = tmp_path / "uploaded.zip"
    with ZipFile(zip_path, "w", ZIP_DEFLATED) as archive:
        for path in source.rglob("*"):
            if path.is_file():
                archive.write(path, path.relative_to(source))

    runner_temp = tmp_path / "render runner"
    destination = runner_temp / download["path"].removeprefix("${{ runner.temp }}/")
    # download-artifact v4.3.0 uses the artifact name as an extra directory
    # for downloads by ID unless merge-multiple is explicitly enabled.
    extracted = (
        destination if download.get("merge-multiple") == "true" else (destination / artifact_name)
    )
    with ZipFile(zip_path) as archive:
        archive.extractall(extracted)

    result = run((destination, output, log, env))
    assert result.returncode == 0, result.stderr
    assert (destination / "results.json").read_bytes() == (source / "results.json").read_bytes()
    assert len(list(output.glob("*.html"))) == 3
