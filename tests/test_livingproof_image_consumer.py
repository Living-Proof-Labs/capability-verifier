# SPDX-License-Identifier: Apache-2.0
"""The focused image consumer must not use network installs or process refused results."""

import json
import os
import platform
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools/smoke_livingproof_image.sh"
WORKFLOW = ROOT / ".github/workflows/livingproof-image-consumer.yml"
ARCH = {"x86_64": "amd64", "aarch64": "arm64"}[platform.machine()]
REF = (
    "ghcr.io/living-proof-labs/livingproof:2.2.6"
    "@sha256:fb3c8a0a640e9220f42d281a103acfa1dc272c01923c7abeec67aef1b00a0857"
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
    assert "tools/consumer_smoke.py fixtures" in fixture["steps"][3]["run"]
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
