# SPDX-License-Identifier: Apache-2.0
"""Release-bound simulator registry provenance, independent of GitHub or PyPI availability."""

import hashlib
import io
import json
import urllib.error
from zipfile import ZipFile

import pytest

from capability_verifier import registry_runner, repin

DIST = registry_runner.DIST
REPO = registry_runner.REPOSITORY
VERSION = "3.9.31"
TAG = f"v{VERSION}"
COMMIT = "1" * 40
WHEEL = f"livingproof_sim_mujoco-{VERSION}-py3-none-any.whl"
SDIST = f"livingproof_sim_mujoco-{VERSION}.tar.gz"
FILE_ROOT = "https://files.pythonhosted.org/packages/aa/bb/" + "c" * 60 + "/"
PYPROJECT = """
[project]
name = "livingproof-unitree-g1"
dependencies = ["livingproof-sim-mujoco[torch,media]>=3.9.21"]
[tool.uv.sources]
torch = { index = "pytorch-cpu" }
"""
RUNNER = {"repository": REPO, "tag": TAG, "commit": COMMIT}
EVIDENCE_LOCK = {"releases": {"runner": RUNNER}}


def _wheel(version=VERSION):
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr(
            f"livingproof_sim_mujoco-{VERSION}.dist-info/METADATA",
            f"Metadata-Version: 2.4\nName: livingproof-sim-mujoco\nVersion: {version}\n",
        )
    return data.getvalue()


def _artifacts(wheel=None):
    data = {WHEEL: _wheel() if wheel is None else wheel, SDIST: b"source distribution"}
    return {
        name: {"url": FILE_ROOT + name, "hash": "sha256:" + hashlib.sha256(value).hexdigest()}
        for name, value in data.items()
    }, data


def _lock(files, version=VERSION):
    w, s = (files[n] for n in (WHEEL, SDIST))
    return f"""
[[package]]
name = "livingproof-unitree-g1"
source = {{ editable = "." }}
[package.metadata]
requires-dist = [{{ name = "{DIST}", extras = ["media", "torch"], specifier = ">=3.9.21" }}]

[[package]]
name = "{DIST}"
version = "{version}"
source = {{ registry = "https://pypi.org/simple" }}
sdist = {{ url = "{s["url"]}", hash = "{s["hash"]}" }}
wheels = [{{ url = "{w["url"]}", hash = "{w["hash"]}" }}]
"""


def _published(files):
    release = {
        "tag_name": TAG,
        "draft": False,
        "prerelease": False,
        "immutable": True,
        "published_at": "2026-12-02T00:00:00Z",
        "assets": [{"name": name, "digest": file["hash"]} for name, file in files.items()],
    }
    index = {
        "info": {"name": DIST, "version": VERSION},
        "urls": [
            {
                "filename": name,
                "url": file["url"],
                "yanked": False,
                "digests": {"sha256": file["hash"][7:]},
            }
            for name, file in files.items()
        ],
    }
    return release, index


def _fetch(files, data, release, index):
    urls = {
        f"{registry_runner.RELEASE_API}/{TAG}": json.dumps(release).encode(),
        f"https://pypi.org/pypi/{DIST}/{VERSION}/json": json.dumps(index).encode(),
        files[WHEEL]["url"]: data[WHEEL],
    }
    return urls.__getitem__


def test_accepts_exact_registry_bytes_without_replacing_git_tag_provenance():
    files, data = _artifacts()
    release, index = _published(files)
    fetch = _fetch(files, data, release, index)
    assert registry_runner.locked_files(RUNNER, PYPROJECT, _lock(files)) == files
    assert (
        repin.check(
            EVIDENCE_LOCK,
            PYPROJECT,
            lambda repo, tag: COMMIT,
            uv_lock=_lock(files),
            publication=lambda r, f: registry_runner.verify_publication(r, f, fetch),
        )
        == []
    )
    moved = repin.check(EVIDENCE_LOCK, PYPROJECT, lambda repo, tag: "2" * 40, uv_lock=_lock(files))
    assert len(moved) == 1 and "not the locked" in moved[0]


def test_rejects_unresolved_or_noncanonical_registry_lock():
    files, _ = _artifacts()
    lock = _lock(files)
    attempts = [
        (PYPROJECT, None, "requires a generated uv.lock"),
        (PYPROJECT, _lock(files, "3.9.32"), "exact evidence tag version"),
        (
            PYPROJECT,
            lock.replace("https://pypi.org/simple", "https://example.test"),
            "canonical PyPI",
        ),
        (
            PYPROJECT,
            lock.replace("https://files.pythonhosted.org", "https://bad.test"),
            "noncanonical",
        ),
        (PYPROJECT, lock.replace(files[WHEEL]["hash"], "sha256:no"), "valid SHA256"),
        (PYPROJECT + 'livingproof_sim_mujoco = { index = "other" }\n', lock, "source override"),
        (PYPROJECT.replace(">=3.9.21", ">=3.9.32"), lock, "does not satisfy"),
        (PYPROJECT.replace("torch,media", "media"), lock, "declaration differs"),
    ]
    for project, uv_lock, expected in attempts:
        problems = repin.check(EVIDENCE_LOCK, project, uv_lock=uv_lock)
        assert len(problems) == 1 and expected in problems[0]


def test_rejects_wrong_unpublished_or_yanked_registry_origins():
    files, data = _artifacts()
    for case in ("mutable", "draft", "github-digest", "pypi-project", "yanked", "pypi-digest"):
        release, index = _published(files)
        if case == "mutable":
            release["immutable"] = False
        elif case == "draft":
            release["draft"] = True
        elif case == "github-digest":
            release["assets"][0]["digest"] = "sha256:" + "1" * 64
        elif case == "pypi-project":
            index["info"]["name"] = "other-project"
        elif case == "yanked":
            index["urls"][0]["yanked"] = True
        elif case == "pypi-digest":
            index["urls"][0]["digests"]["sha256"] = "1" * 64
        with pytest.raises(ValueError):
            registry_runner.verify_publication(RUNNER, files, _fetch(files, data, release, index))

    def missing(url):
        raise urllib.error.HTTPError(url, 404, "not found", {}, None)

    problems = repin.check(
        EVIDENCE_LOCK,
        PYPROJECT,
        uv_lock=_lock(files),
        publication=lambda r, f: registry_runner.verify_publication(r, f, missing),
    )
    assert len(problems) == 1 and "404" in problems[0]


def test_rejects_wrong_actual_bytes_and_wrong_internal_wheel_identity():
    files, data = _artifacts()
    release, index = _published(files)
    data[WHEEL] = b"changed independently of index metadata"
    with pytest.raises(ValueError, match="wheel bytes differ"):
        registry_runner.verify_publication(RUNNER, files, _fetch(files, data, release, index))
    files, data = _artifacts(_wheel("3.9.32"))
    release, index = _published(files)
    with pytest.raises(ValueError, match="metadata identity differs"):
        registry_runner.verify_publication(RUNNER, files, _fetch(files, data, release, index))
