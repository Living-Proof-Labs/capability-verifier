# SPDX-License-Identifier: Apache-2.0
"""A declared line whose descriptor takes {thresholds} gets the caller's file (#423).

The descriptor here is a synthetic fixture that names the token and no value. The
verifier passes the caller's file through. It never computes one, and it refuses a
file that is not a plain JSON object inside the caller's checkout. Each test fails
when the change it covers is reverted.
"""

import json

import pytest
from declared_fixture import LINE, ROOT, make_repository, resources

from capability_verifier import evaluators
from capability_verifier import run as run_module
from capability_verifier.run import run

EVIDENCE = ROOT / "tests/fixtures/corner/g1-stock/manifest.json"


@pytest.fixture(scope="module")
def fixture_repository(tmp_path_factory):
    return make_repository(tmp_path_factory.mktemp("declared-package"))


def _file(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content if isinstance(content, str) else json.dumps(content))
    return path


def test_a_line_that_takes_thresholds_is_refused_when_the_caller_gave_none(
    fixture_repository, tmp_path
):
    repo, commit = fixture_repository
    with pytest.raises(evaluators.Refusal, match=r"\{thresholds\} was not given"):
        run(EVIDENCE, LINE, tmp_path / "out", **resources(repo, commit, takes_thresholds=True))
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("verdict", ["PASS", "FAIL"])
def test_the_callers_file_reaches_the_declared_line_and_its_verdict_is_graded(
    verdict, fixture_repository, tmp_path
):
    repo, commit = fixture_repository
    given = _file(tmp_path / "caller/limits.json", {"verdict": verdict})
    result = run(
        EVIDENCE,
        LINE,
        tmp_path / "out",
        thresholds=given,
        phase="trial",
        **resources(repo, commit, takes_thresholds=True),
    )
    assert result["grade"] == verdict


def test_the_command_line_reads_the_file_inside_the_resource_root(
    fixture_repository, tmp_path, monkeypatch, capsys
):
    repo, commit = fixture_repository
    _file(tmp_path / "caller/config/limits.json", {"verdict": "FAIL"})
    lines = tmp_path / "lines.txt"
    lines.write_text(LINE + "\n")
    monkeypatch.setattr(
        run_module,
        "run",
        lambda evidence, text, out, **kw: run(
            evidence, text, out, **kw, **resources(repo, commit, takes_thresholds=True)
        ),
    )
    code = run_module.main(
        [
            str(EVIDENCE),
            str(tmp_path / "out"),
            "--evaluators",
            str(lines),
            "--resource-root",
            str(tmp_path / "caller"),
            "--thresholds",
            "config/limits.json",
        ]
    )
    assert code == 0
    assert capsys.readouterr().out.strip() == "FAIL"


def test_an_empty_thresholds_argument_is_no_file_so_the_line_is_refused(
    fixture_repository, tmp_path, monkeypatch, capsys
):
    repo, commit = fixture_repository
    lines = tmp_path / "lines.txt"
    lines.write_text(LINE + "\n")
    monkeypatch.setattr(
        run_module,
        "run",
        lambda evidence, text, out, **kw: run(
            evidence, text, out, **kw, **resources(repo, commit, takes_thresholds=True)
        ),
    )
    code = run_module.main(
        [str(EVIDENCE), str(tmp_path / "out"), "--evaluators", str(lines), "--thresholds", ""]
    )
    assert code == 2
    assert "{thresholds} was not given" in capsys.readouterr().err


@pytest.mark.parametrize(
    "case",
    ["parent-segment", "absolute", "symlink-file", "symlink-directory", "missing", "directory"]
    + ["not-json", "not-an-object", "duplicate-key", "too-large"],
)
def test_a_file_that_is_not_a_plain_json_object_inside_the_checkout_is_refused(case, tmp_path):
    root = tmp_path / "caller"
    _file(root / "ok.json", {"verdict": "PASS"})
    outside = _file(tmp_path / "outside.json", {"verdict": "PASS"})
    name = "ok.json"
    if case == "parent-segment":
        name = "../outside.json"
    elif case == "absolute":
        name = str(outside)
    elif case == "symlink-file":
        (root / "link.json").symlink_to(outside)
        name = "link.json"
    elif case == "symlink-directory":
        (root / "dir").symlink_to(tmp_path)
        name = "dir/outside.json"
    elif case == "missing":
        name = "absent.json"
    elif case == "directory":
        (root / "folder.json").mkdir()
        name = "folder.json"
    elif case == "not-json":
        name = _file(root / "bad.json", "not json").name
    elif case == "not-an-object":
        name = _file(root / "list.json", "[1]").name
    elif case == "duplicate-key":
        name = _file(root / "dup.json", '{"a": 1, "a": 2}').name
    elif case == "too-large":
        name = _file(root / "big.json", '{"a": "' + "x" * evaluators.MAX_RESOURCE_BYTES + '"}').name
    with pytest.raises(evaluators.Refusal, match="thresholds"):
        evaluators.caller_resource(name, root=root, name="thresholds")


def test_a_good_file_is_returned_and_none_means_not_given(tmp_path):
    root = tmp_path / "caller"
    good = _file(root / "nested/ok.json", {"verdict": "PASS"})
    assert evaluators.caller_resource("nested/ok.json", root=root, name="thresholds") == good
    assert evaluators.caller_resource("", root=root, name="thresholds") is None
    assert evaluators.caller_resource(None, name="thresholds") is None


def test_a_file_that_is_not_valid_is_refused_before_the_package_installs(
    fixture_repository, tmp_path
):
    repo, commit = fixture_repository
    bad = _file(tmp_path / "limits.json", "[1]")
    declared = resources(repo, commit, takes_thresholds=True)

    def guarded(command, **kwargs):
        if command[:2] == ["uv", "pip"] or command[:2] == ["uv", "venv"]:
            raise AssertionError("installed before checking the caller's resource")
        return declared["run"](command, **kwargs)

    with pytest.raises(evaluators.Refusal, match="thresholds"):
        run(
            EVIDENCE,
            LINE,
            tmp_path / "out",
            thresholds=bad,
            phase="trial",
            **{**declared, "run": guarded},
        )
