# SPDX-License-Identifier: Apache-2.0
"""Bind the registry-installed simulator to the existing verification release lock."""

from __future__ import annotations

import hashlib
import io
import json
import re
import tomllib
import urllib.request
from email.parser import BytesParser
from zipfile import BadZipFile, ZipFile

DIST = "livingproof-sim-mujoco"
REPOSITORY = "Living-Proof-Labs/livingproof-sim-mujoco"
PYPI = "https://pypi.org/simple"
RELEASE_API = f"https://api.github.com/repos/{REPOSITORY}/releases/tags"
WHEEL_PREFIX = "livingproof_sim_mujoco"
DIGEST = re.compile(r"[0-9a-f]{64}")
VERSION = r"\d+\.\d+\.\d+"
REQUIREMENT = re.compile(rf"{DIST}(?:\[([a-zA-Z0-9_, -]+)\])?\s*(>=|==)\s*({VERSION})")
REGISTRY_PATH = re.compile(
    r"https://files\.pythonhosted\.org/packages/(?:[0-9a-f]{2}/){2}[0-9a-f]{60}/"
)
MAX_DOWNLOAD = 64 * 1024 * 1024


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _version_tuple(version):
    return tuple(map(int, version.split(".")))


def _name(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def locked_files(runner: dict, pyproject: str, uv_lock: str | None) -> dict:
    """Return the canonical locked wheel/source records, or refuse before network I/O."""
    _require(runner["repository"] == REPOSITORY, "unexpected registry runner repository")
    tag = runner["tag"]
    _require(bool(re.fullmatch(rf"v{VERSION}", tag)), "registry runner needs a released tag")
    version = tag.removeprefix("v")
    manifest = tomllib.loads(pyproject)
    _require(uv_lock is not None, "registry runner requires a generated uv.lock")
    packages = tomllib.loads(uv_lock).get("package", [])
    project = manifest["project"]
    uv = manifest.get("tool", {}).get("uv", {})

    for source in uv.get("sources", {}):
        _require(_name(source) != DIST, "registry runner has a source override")
    declarations = [
        value
        for value in project.get("dependencies", [])
        if _name(re.split(r"[\[\s@<>=!~;]", value, maxsplit=1)[0]) == DIST
    ]
    req = REQUIREMENT.fullmatch(declarations[0]) if len(declarations) == 1 else None
    _require(req is not None, "registry runner needs one direct versioned PyPI requirement")
    extras, op, floor = req.groups()
    names = sorted(_name(extra.strip()) for extra in extras.split(",")) if extras else []
    _require(all(names) and len(set(names)) == len(names), "duplicate or invalid runner extras")
    satisfies = _version_tuple(version) >= _version_tuple(floor) if op == ">=" else version == floor
    _require(satisfies, "registry runner tag does not satisfy the manifest")

    roots = [
        p
        for p in packages
        if p.get("name") == project["name"]
        and p.get("source") in ({"editable": "."}, {"virtual": "."})
    ]
    _require(len(roots) == 1, "uv.lock does not contain exactly one local root package")
    requires = [
        value
        for value in roots[0].get("metadata", {}).get("requires-dist", [])
        if value.get("name") == DIST
    ]
    expected = {"name": DIST, "specifier": op + floor}
    if names:
        expected["extras"] = names
    locked_req = requires[0].copy() if len(requires) == 1 else {}
    if "extras" in locked_req:
        locked_req["extras"] = sorted(locked_req["extras"])
    _require(locked_req == expected, "uv.lock runner declaration differs from pyproject.toml")
    runners = [p for p in packages if p.get("name") == DIST]
    _require(len(runners) == 1, "uv.lock must resolve exactly one registry runner")
    resolved = runners[0]
    _require(
        resolved.get("source") == {"registry": PYPI} and resolved.get("version") == version,
        "uv.lock runner is not the exact evidence tag version from canonical PyPI",
    )
    wheels = resolved.get("wheels", [])
    _require(len(wheels) == 1, "registry runner must provide one universal wheel")
    result = {
        f"{WHEEL_PREFIX}-{version}-py3-none-any.whl": wheels[0],
        f"{WHEEL_PREFIX}-{version}.tar.gz": resolved.get("sdist"),
    }
    for name, item in result.items():
        _require(isinstance(item, dict), f"uv.lock missing registry artifact {name}")
        url = item.get("url", "")
        _require(
            url.endswith("/" + name) and bool(REGISTRY_PATH.fullmatch(url[: -len(name)])),
            f"uv.lock has a noncanonical registry URL for {name}",
        )
        digest = item.get("hash", "")
        _require(
            digest.startswith("sha256:") and bool(DIGEST.fullmatch(digest.removeprefix("sha256:"))),
            f"uv.lock missing valid SHA256 for {name}",
        )
    return result


def _fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "livingproof-registry-runner"})
    with urllib.request.urlopen(request, timeout=30) as response:
        _require(response.geturl() == url, "unexpected registry provenance redirect")
        data = response.read(MAX_DOWNLOAD + 1)
    _require(len(data) <= MAX_DOWNLOAD, "registry provenance response too large")
    return data


def verify_publication(runner: dict, files: dict, fetch=_fetch):
    """Prove both locked artifacts are originals and verify the universal wheel's bytes."""
    version = runner["tag"].removeprefix("v")
    release = json.loads(fetch(f"{RELEASE_API}/{runner['tag']}"))
    _require(
        release.get("tag_name") == runner["tag"]
        and release.get("immutable") is True
        and release.get("draft") is False
        and release.get("prerelease") is False
        and bool(release.get("published_at")),
        "registry runner GitHub release is not published and immutable",
    )
    index = json.loads(fetch(f"https://pypi.org/pypi/{DIST}/{version}/json"))
    info = index.get("info", {})
    _require(
        _name(info.get("name", "")) == DIST and info.get("version") == version,
        "PyPI project or version differs from evidence release",
    )
    for name, file in files.items():
        originals = [a for a in release.get("assets", []) if a.get("name") == name]
        published = [a for a in index.get("urls", []) if a.get("filename") == name]
        _require(
            len(originals) == 1 and originals[0].get("digest") == file["hash"],
            f"immutable GitHub asset differs from locked {name}",
        )
        _require(
            len(published) == 1
            and published[0].get("yanked") is False
            and published[0].get("url") == file["url"]
            and published[0].get("digests", {}).get("sha256") == file["hash"][7:],
            f"public PyPI artifact differs from locked {name}",
        )
        if name.endswith(".whl"):
            content = fetch(file["url"])
            _require(
                hashlib.sha256(content).hexdigest() == file["hash"][7:],
                "public PyPI runner wheel bytes differ from the evidence lock",
            )
            metadata_path = f"{WHEEL_PREFIX}-{version}.dist-info/METADATA"
            try:
                with ZipFile(io.BytesIO(content)) as wheel:
                    _require(
                        wheel.namelist().count(metadata_path) == 1,
                        "registry runner wheel has no unique METADATA",
                    )
                    info = wheel.getinfo(metadata_path)
                    _require(info.file_size <= 1024 * 1024, "registry runner METADATA too large")
                    metadata = BytesParser().parsebytes(wheel.read(info))
            except BadZipFile as exc:
                raise ValueError("registry runner wheel is not a valid ZIP archive") from exc
            _require(
                len(metadata.get_all("Name", [])) == len(metadata.get_all("Version", [])) == 1
                and _name(metadata["Name"]) == DIST
                and metadata["Version"] == version,
                "registry runner wheel metadata identity differs from the evidence lock",
            )
