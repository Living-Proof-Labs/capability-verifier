# SPDX-License-Identifier: Apache-2.0
"""tools/network_tests.py exits non-zero on a skip or an empty run, end to end (#303).

test_network_tests_ci.py checks the JUnit parsing. These run the runner's main() against a
scratch tests/ tree, so the exit code the Verify step sees is checked too: pytest itself
exits 0 when a case is skipped, so only the runner's own check can fail that run. They
also check the registry redirect handler for every redirect code urllib follows.

Proposed by Vera in the capability-verifier#304 review.
"""

import importlib.util
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def runner():
    return _load("network_tests_exit", "tools/network_tests.py")


def _tree(tmp_path, monkeypatch, runner, body):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_scratch.py").write_text(
        f"# mentions {runner.SWITCH}\nimport os\nimport pytest\n\n{body}", encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)


def test_a_skip_fails_the_run_even_though_pytest_passes(runner, tmp_path, monkeypatch, capsys):
    _tree(
        tmp_path,
        monkeypatch,
        runner,
        "def test_ok():\n    pass\n\n\ndef test_skipped():\n    pytest.skip('no network')\n",
    )
    assert runner.main() == 1
    assert (
        "skipped with the network on: tests.test_scratch::test_skipped" in capsys.readouterr().err
    )


def test_the_switch_is_on_in_the_run(runner, tmp_path, monkeypatch):
    _tree(
        tmp_path,
        monkeypatch,
        runner,
        f"def test_switch():\n    assert os.environ.get({runner.SWITCH!r}) == '1'\n",
    )
    monkeypatch.delenv(runner.SWITCH, raising=False)
    assert runner.main() == 0


def test_an_empty_run_fails(runner, tmp_path, monkeypatch, capsys):
    _tree(tmp_path, monkeypatch, runner, "def helper():\n    pass\n")
    assert runner.main() != 0
    assert "no network tests ran" in capsys.readouterr().err


def test_a_failure_fails_the_run(runner, tmp_path, monkeypatch):
    _tree(tmp_path, monkeypatch, runner, "def test_broken():\n    assert False\n")
    assert runner.main() != 0


@pytest.mark.parametrize("code", [301, 302, 303, 307, 308])
@pytest.mark.parametrize(
    ("target", "kept"),
    [
        ("https://registry-1.docker.io/v2/other", True),
        ("https://s3.example.com/blob?sig=1", False),
        ("https://evil.registry-1.docker.io/v2/x", False),
        ("https://registry-1.docker.io.example.com/v2/x", False),
        ("https://REGISTRY-1.DOCKER.IO/v2/other", True),
    ],
)
def test_the_registry_token_stays_on_the_registry_host(code, target, kept):
    base = _load("hallway_python_base_review_exit", "tests/test_hallway_python_base_review.py")
    request = urllib.request.Request(
        "https://registry-1.docker.io/v2/library/python/blobs/sha256:00",
        headers={"Authorization": "Bearer t", "Accept": "x"},
    )
    moved = base.SameHostAuthRedirect().redirect_request(request, None, code, "moved", {}, target)
    assert moved is not None
    assert (moved.get_header("Authorization") == "Bearer t") is kept
    assert moved.get_header("Accept") == "x"
