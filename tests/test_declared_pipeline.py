# SPDX-License-Identifier: Apache-2.0
import copy
import hashlib
import json
import shutil

import pytest
from declared_fixture import LINE, ROOT, make_repository, resources

from capability_verifier import evaluators
from capability_verifier.run import run, verified_trials

EVIDENCE = ROOT / "tests/fixtures/corner/g1-stock/manifest.json"


@pytest.fixture(scope="module")
def fixture_repository(tmp_path_factory):
    return make_repository(tmp_path_factory.mktemp("declared-package"))


@pytest.mark.parametrize("mode", ["PASS", "FAIL"])
def test_real_declared_package_runs_and_grades(mode, fixture_repository, tmp_path):
    repo, commit = fixture_repository
    result = run(EVIDENCE, LINE, tmp_path / "out", phase="trial", **resources(repo, commit, mode))
    assert result["grade"] == mode
    selection = json.loads((tmp_path / "out/media-selection.json").read_bytes())
    assert all(row["status"] == mode for row in selection["trials"])
    assert result["provenance"][0]["commit"] == commit
    assert result["provenance"][0]["installed_version"] == "1.0.0"
    assert result["input_sha256"] == hashlib.sha256(EVIDENCE.read_bytes()).hexdigest()
    assert (tmp_path / "out/evaluators/declared-fixture/stock-seed-01.json").is_file()


@pytest.mark.parametrize("mode", ["missing", "refused", "error", "dependency", "wrong-reference"])
def test_failed_declared_execution_never_writes_a_grade(mode, fixture_repository, tmp_path):
    repo, commit = fixture_repository
    with pytest.raises(evaluators.Refusal):
        run(
            EVIDENCE,
            LINE,
            tmp_path / "out",
            phase="trial",
            **resources(
                repo, commit, "PASS" if mode == "dependency" else mode, mode == "dependency"
            ),
        )
    assert not (tmp_path / "out").exists()


def test_no_declaration_does_not_install_and_has_no_grade(tmp_path):
    def forbidden(*args, **kwargs):
        raise AssertionError("undeclared execution")

    result = run(EVIDENCE, "", tmp_path / "out", run=forbidden, fetch=forbidden)
    assert "grade" not in result
    assert result["provenance"] == []
    selection = json.loads((tmp_path / "out/media-selection.json").read_bytes())
    assert all(row["status"] is None for row in selection["trials"])


@pytest.mark.parametrize(
    "kind",
    [
        "boolean",
        "duplicate",
        "missing",
        "changed",
        "escape",
        "symlink",
        "exception",
        "bad-json",
        "configuration-type",
        "plan-type",
        "trajectory",
    ],
)
def test_invalid_current_inputs_refuse_before_evaluators(kind, tmp_path):
    shutil.copytree(EVIDENCE.parent, tmp_path / "evidence")
    path = tmp_path / "evidence/manifest.json"
    document = json.loads(path.read_bytes())
    trial = document["trials"]["results"][0]
    observation = path.parent / trial["path"]
    if kind == "boolean":
        trial["index"] = True
    elif kind == "duplicate":
        document["trials"]["results"].append(copy.deepcopy(trial))
    elif kind == "missing":
        observation.unlink()
    elif kind == "changed":
        observation.write_text("{}")
    elif kind == "escape":
        trial["path"] = "../outside.json"
    elif kind == "symlink":
        data = observation.read_bytes()
        observation.unlink()
        external = tmp_path / "outside.json"
        external.write_bytes(data)
        observation.symlink_to(external)
    elif kind == "exception":
        trial["exception"] = {"message": "runner failed"}
    elif kind == "configuration-type":
        document["configuration"] = []
    elif kind == "plan-type":
        document["plan"]["trials"] = True
    elif kind == "trajectory":
        trial["trajectory_sha256"] = "0" * 64
    else:
        observation.write_text("not json")
        trial["sha256"] = hashlib.sha256(observation.read_bytes()).hexdigest()
    path.write_text(json.dumps(document))
    with pytest.raises((evaluators.Refusal, OSError)):
        verified_trials(path)


@pytest.mark.parametrize("field", ["lock", "robot", "world", "run_id"])
def test_bundle_metadata_refuses_cleanly(field, tmp_path, monkeypatch):
    from capability_verifier.run import write_bundle

    document = json.loads(EVIDENCE.read_bytes())
    document.pop(field, None)
    monkeypatch.setenv("SOURCE_COMMIT", "a" * 40)
    monkeypatch.setenv("LIVINGPROOF_VERIFIER_VERSION", "dev")
    with pytest.raises(evaluators.Refusal, match="report bundle requires"):
        write_bundle(document, EVIDENCE, tmp_path, {"decisions": []})
    assert not (tmp_path / "bundle").exists()


def test_identical_observations_cannot_swap_trial_citations(
    fixture_repository, tmp_path, monkeypatch
):
    shutil.copytree(EVIDENCE.parent, tmp_path / "evidence")
    path = tmp_path / "evidence/manifest.json"
    manifest = json.loads(path.read_bytes())
    first = manifest["trials"]["results"][0]
    second = copy.deepcopy(first)
    second["index"] = 2
    second["path"] = "other-observation.json"
    (path.parent / second["path"]).write_bytes((path.parent / first["path"]).read_bytes())
    manifest["trials"]["results"] = [first, second]
    manifest["trials"]["count"] = manifest["plan"]["trials"]["count"] = 2
    path.write_text(json.dumps(manifest))
    repo, commit = fixture_repository
    original = evaluators.run_lines

    def swapped(*args, **kwargs):
        records = original(*args, **kwargs)
        assert records[0].outcome == "result"
        for document in records[0].documents:
            for item in document["inputs"]:
                if item["role"] == "observation":
                    item["uri"] = first["path"]
        return records

    monkeypatch.setattr(evaluators, "run_lines", swapped)
    with pytest.raises(evaluators.Refusal, match="observation"):
        run(path, LINE, tmp_path / "out", phase="trial", **resources(repo, commit))
    assert not (tmp_path / "out").exists()


def test_public_smoke_artifacts_are_readable_without_fixture_checkout(tmp_path, monkeypatch):
    import sys

    import consumer_smoke

    output = tmp_path / "public"
    monkeypatch.setenv("SOURCE_COMMIT", "a" * 40)
    monkeypatch.setenv("LIVINGPROOF_VERIFIER_VERSION", "dev")
    monkeypatch.setattr(sys, "argv", ["consumer_smoke.py", str(output)])
    consumer_smoke.main()
    assert not (output / "fixture-repository").exists()
    for path in [output, *output.rglob("*")]:
        required = 0o005 if path.is_dir() else 0o004
        assert path.stat().st_mode & required == required
