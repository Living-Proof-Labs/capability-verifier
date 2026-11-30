# SPDX-License-Identifier: Apache-2.0
"""Local Git evaluator fixture through the real public loader/install/result contract.

Only transport of fixture/grader is mapped to a local Git repository. Production
resolution, wheel installation, result validation and execution are not bypassed.
"""

import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINE = "fixture/grader@v1.0.0/livingproof-evaluator.json"


def make_repository(work):
    repo = work.resolve() / "fixture-repository"
    shutil.copytree(ROOT / "tests/fixtures/declared-grader", repo)
    for command in (
        ["git", "init", "-q"],
        ["git", "add", "."],
        [
            "git",
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "commit",
            "-qm",
            "contract fixture",
        ],
    ):
        subprocess.run(command, cwd=repo, check=True)
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    return repo, commit


def resources(repo, commit, mode="PASS", dependency_error=False):
    descriptor = {
        "format": "livingproof-evaluator-implementation/1",
        "id": "declared-fixture",
        "kind": "scenario",
        "grading": "robot",
        "package": {"name": "declared-grader-fixture"},
        "runtime": {"python": "3.12"},
        "entrypoint": {"module": "declared_grader_fixture"},
        "arguments": ["{evidence_manifest}", "{result_dir}", "--mode", mode],
        "exit_codes": {"0": "result", "2": "refused"},
        "result": "livingproof-evaluator-result/1.1.0",
    }

    def fetch(url):
        from capability_verifier.evaluators import NotFound

        if "/schema/" not in url:
            raise NotFound(url)
        path = ROOT / "tests/fixtures/evaluator-schemas" / url.split("/schema/", 1)[1]
        if not path.is_file():
            raise NotFound(url)
        return path.read_bytes()

    def resolve(repository, tag):
        if repository == "Living-Proof-Labs/livingproof-evaluator":
            return "109f25cbe83ad0f01f6f773737c10e7fb5092dec"
        assert repository == "fixture/grader"
        return commit

    def process(command, **kwargs):
        if command[:2] == ["git", "ls-remote"]:
            assert command[-1] in {"refs/heads/v1.0.0", "refs/heads/v1.13.0"}
            return subprocess.CompletedProcess(command, 0, "", "")
        if command[:3] == ["uv", "pip", "install"]:
            assert command[-1] == f"git+https://github.com/fixture/grader@{commit}"
            if dependency_error:
                return subprocess.CompletedProcess(command, 1, "", "fixture dependency unavailable")
            command = [*command[:-1], f"git+{repo.as_uri()}@{commit}"]
        return subprocess.run(command, check=False, **kwargs)

    return {
        "fetch": fetch,
        "resolve": resolve,
        "run": process,
        "injected": {LINE: json.dumps(descriptor).encode()},
    }
