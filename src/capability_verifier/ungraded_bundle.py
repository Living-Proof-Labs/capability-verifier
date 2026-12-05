# SPDX-License-Identifier: Apache-2.0
"""Build an ungraded capability bundle 1.1.0 from an evidence manifest, with no simulator.

    python -m capability_verifier.ungraded_bundle MANIFEST IDENTITY OUT

``MANIFEST`` is an evidence manifest (``livingproof-hallway-evidence/2.0.0``). Only its
``format`` and ``trials.results[]`` (``index``, ``path``, ``sha256``) are read. Each listed
file must sit inside the manifest's directory and match its digest.

``IDENTITY`` is a JSON object the caller states: ``run_id``, ``spec`` (``repository``,
``tag``, ``commit``, ``capability``, ``revision``), ``system`` and ``environment`` (``id``,
``version``). It is checked against the bundle schema's patterns and copied unchanged.

``OUT`` receives ``manifest.json`` and ``evidence/``: one result per trial, that trial's
file as its evidence. Nothing is assessed. There is no decision, no grade and no scenario
assessment, and ``assessment.decisions`` is empty. The reporter still requires a policy
and an aggregation, so they are named ``ungraded`` and ``none``. Evaluator results are
appended afterwards by ``collect.py``. This module names no evaluator (#340).

The producer is this verifier: ``LIVINGPROOF_VERIFIER_VERSION`` is ``X.Y.Z`` or ``dev``
(written as ``0.0.0``), and the commit is ``SOURCE_COMMIT`` or this checkout's HEAD.

Exit 0 when the bundle is written. Exit 1, with nothing written, on any refusal. Exit 2
on a usage error.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

from capability_verifier.hallway import EVIDENCE_V2

FORMATS = (EVIDENCE_V2,)
BUNDLE_VERSION = "1.1.0"
ASSESSMENT_FORMAT = "livingproof-run-assessment/0.1"
POLICY = {"id": "ungraded", "version": "1.0.0"}
AGGREGATION = {"id": "none", "version": "1.0.0"}
SHA256 = re.compile(r"^[0-9a-f]{64}$")
COMMIT = re.compile(r"^[0-9a-f]{40}$")
TAG = re.compile(r"^v\d+\.\d+\.\d+$")
VERSION = re.compile(r"^\d+\.\d+\.\d+$")
ROOT = Path(__file__).resolve().parents[2]


class Refused(ValueError):
    """The manifest, its files or the stated identity cannot make a bundle."""


def _text(value, where: str) -> str:
    if not isinstance(value, str) or not value:
        raise Refused(f"{where} must be a non-empty string")
    return value


def _matching(value, pattern: re.Pattern, where: str) -> str:
    if not isinstance(value, str) or not pattern.match(value):
        raise Refused(f"{where} {value!r} does not match {pattern.pattern}")
    return value


def identity(document) -> dict:
    """The stated run identity, checked against the bundle schema's patterns."""
    if not isinstance(document, dict):
        raise Refused("identity must be a JSON object")
    spec = document.get("spec")
    if not isinstance(spec, dict):
        raise Refused("identity.spec must be an object")
    checked = {
        "run_id": _text(document.get("run_id"), "identity.run_id"),
        "spec": {
            "repository": _text(spec.get("repository"), "identity.spec.repository"),
            "tag": _matching(spec.get("tag"), TAG, "identity.spec.tag"),
            "commit": _matching(spec.get("commit"), COMMIT, "identity.spec.commit"),
            "capability": _text(spec.get("capability"), "identity.spec.capability"),
            "revision": _matching(spec.get("revision"), VERSION, "identity.spec.revision"),
        },
    }
    for key in ("system", "environment"):
        part = document.get(key)
        if not isinstance(part, dict):
            raise Refused(f"identity.{key} must be an object")
        checked[key] = {
            "id": _text(part.get("id"), f"identity.{key}.id"),
            "version": _matching(part.get("version"), VERSION, f"identity.{key}.version"),
        }
    return checked


def trials(manifest: dict, root: Path) -> list[dict]:
    """The recorded trials, each file inside ``root`` and matching its digest."""
    if not isinstance(manifest, dict) or manifest.get("format") not in FORMATS:
        found = manifest.get("format") if isinstance(manifest, dict) else None
        raise Refused(f"evidence manifest format {found!r} is not one of {', '.join(FORMATS)}")
    listed = manifest.get("trials")
    listed = listed.get("results") if isinstance(listed, dict) else None
    if not isinstance(listed, list) or not listed:
        raise Refused("the evidence manifest lists no trials")
    seen, out = set(), []
    for number, entry in enumerate(listed):
        where = f"trials.results[{number}]"
        if not isinstance(entry, dict):
            raise Refused(f"{where} must be an object")
        index, path, digest = entry.get("index"), entry.get("path"), entry.get("sha256")
        if not isinstance(index, int) or isinstance(index, bool) or index < 0 or index in seen:
            raise Refused(f"{where}.index must be a unique non-negative integer")
        seen.add(index)
        rel = PurePosixPath(_text(path, f"{where}.path"))
        if rel.is_absolute() or ".." in rel.parts or "\\" in path:
            raise Refused(f"{where}.path {path!r} is not inside the recording")
        digest = _matching(digest, SHA256, f"{where}.sha256")
        file = root.joinpath(*rel.parts)
        if not file.is_file():
            raise Refused(f"{where}.path {path} is missing")
        if hashlib.sha256(file.read_bytes()).hexdigest() != digest:
            raise Refused(f"trial {index}: {path} does not match its digest")
        out.append({"index": index, "path": rel.as_posix(), "sha256": digest, "file": file})
    return out


def producer() -> dict:
    raw = os.environ.get("LIVINGPROOF_VERIFIER_VERSION", "").strip()
    if raw == "dev":
        version = "0.0.0"
    else:
        version = raw.removeprefix("v")
        if not VERSION.match(version):
            raise Refused("LIVINGPROOF_VERIFIER_VERSION must be X.Y.Z or 'dev'")
    commit = os.environ.get("SOURCE_COMMIT", "").strip()
    if not commit:
        try:
            commit = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, stderr=subprocess.DEVNULL
            ).strip()
        except (OSError, subprocess.CalledProcessError):
            raise Refused("SOURCE_COMMIT is unset and there is no git checkout") from None
    return {
        "id": "capability-verifier",
        "version": version,
        "commit": _matching(commit, COMMIT, "producer commit"),
    }


def bundle(recorded: list[dict], who: dict, made_by: dict) -> dict:
    results = [
        {
            "id": f"trial-{trial['index']}",
            "spec": dict(who["spec"]),
            "system": dict(who["system"]),
            "environment": dict(who["environment"]),
            "evidence": [
                {
                    "id": "observation",
                    "path": f"evidence/{trial['path']}",
                    "sha256": trial["sha256"],
                }
            ],
            "assessments": [],
            "provenance": {},
            "original_result": {"index": trial["index"]},
        }
        for trial in recorded
    ]
    return {
        "schema_version": BUNDLE_VERSION,
        "producer": made_by,
        "results": results,
        "assessment": {
            "format": ASSESSMENT_FORMAT,
            "policy": dict(POLICY),
            "aggregation": dict(AGGREGATION),
            "decisions": [],
            "runs": [
                {
                    "capability": who["spec"]["capability"],
                    "spec": dict(who["spec"]),
                    "system": dict(who["system"]),
                    "environment": dict(who["environment"]),
                    "run_id": who["run_id"],
                    "result_ids": [result["id"] for result in results],
                    "prototype": None,
                }
            ],
        },
    }


def build(manifest_path: Path, identity_path: Path, out: Path) -> dict:
    """Write the bundle into ``out``; on any refusal nothing is written."""
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        stated = json.loads(identity_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise Refused(f"cannot read input: {error}") from None
    recorded = trials(manifest, manifest_path.parent)
    document = bundle(recorded, identity(stated), producer())
    if out.exists():
        raise Refused(f"{out} already exists")
    out.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{out.name}-", dir=out.parent))
    try:
        for trial in recorded:
            target = staging / "evidence" / trial["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(trial["file"], target)
        (staging / "manifest.json").write_text(json.dumps(document, indent=2) + "\n")
        staging.rename(out)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return document


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 3:
        print(
            "usage: python -m capability_verifier.ungraded_bundle MANIFEST IDENTITY OUT",
            file=sys.stderr,
        )
        return 2
    try:
        document = build(Path(args[0]), Path(args[1]), Path(args[2]))
    except Refused as error:
        print(f"ungraded bundle refused: {error}", file=sys.stderr)
        return 1
    print(f"wrote an ungraded bundle with {len(document['results'])} trial(s) to {args[2]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
