# SPDX-License-Identifier: Apache-2.0
"""Install and run evaluators named by declaration lines.

A line is ``<owner>/<repo>@<ref>/<path>.json``. ``ref`` is a release tag
``vMAJOR.MINOR.PATCH`` or a 40-character commit. Tags are peeled. A branch
of the same name is refused. Blank lines and ``#`` comments are ignored.

    python -m capability_verifier.evaluators check --lines FILE
    python -m capability_verifier.evaluators run --lines FILE \\
        --evidence-manifest MANIFEST --out DIR [--media-dir DIR] [--bundle MANIFEST]

``check`` resolves each line and validates the descriptor. ``run`` then
installs the package from that commit and executes it. A scenario run writes
its trial files into ``{result_dir}``, a directory. ``{result}`` is one file
and is never used on a scenario. This module does not name a particular
evaluator.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import jsonschema
from referencing import Registry, Resource
from referencing.exceptions import Unretrievable
from referencing.jsonschema import DRAFT202012

from capability_verifier import collect
from capability_verifier.evaluator_contract import CONTRACT
from capability_verifier.repin import resolve as resolve_tag

LINE = re.compile(
    r"^(?P<owner>[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)/"
    r"(?P<repo>[A-Za-z0-9][A-Za-z0-9._-]*)@"
    r"(?P<ref>v(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)|[0-9a-f]{40})/"
    r"(?P<path>[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*\.json)$"
)
_SHA = re.compile(r"[0-9a-f]{40}")
_PROVENANCE_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
_PROVENANCE_TAG = re.compile(r"^v(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)$")
# Longer names first so {result_dir} is not read as {result}.
_TOKEN = re.compile(
    r"\{(evidence_manifest|media_dir|result_dir|thresholds|worlds_root|specs_root|world|identity|result)\}"
)
_RESULT_FORMAT = re.compile(r"^livingproof-evaluator-result/1\.\d+\.\d+$")
DEFAULT_TIMEOUT = 30 * 60
RESULT_SCHEMA = "evaluator-result.schema.json"
# Placement knows these kinds. A descriptor kind outside the map is refused.
# The scenario placer is assigned after it is defined.
PLACERS = {
    "integrity": collect._attach_integrity,
    "advisory": collect._attach_advisory,
}
SUPPORTED_MAJORS = {1}
# The contract tag must still peel to this commit. A moved tag is refused.
_PINNED_CONTRACT = ("v1.13.0", "109f25cbe83ad0f01f6f773737c10e7fb5092dec")
PHASES = ("trial", "media", "both")


class Refusal(Exception):
    """A line, descriptor, install, or result this loader will not accept."""


class NotFound(Exception):
    """The requested URL returned HTTP 404."""

    def __init__(self, url: str):
        self.url = url
        super().__init__(url)


class DuplicateKey(Exception):
    def __init__(self, key: str):
        self.key = key
        super().__init__(key)


@dataclass(frozen=True)
class Declaration:
    line: str
    owner: str
    repo: str
    ref: str
    path: str

    @property
    def repository(self) -> str:
        return f"{self.owner}/{self.repo}"

    @property
    def tag(self) -> str | None:
        return None if _SHA.fullmatch(self.ref) else self.ref


@dataclass
class Record:
    line: str
    repo: str
    ref: str
    commit: str
    descriptor_sha256: str
    package_name: str
    installed_version: str | None
    exit_code: int | None
    outcome: str
    note: str | None = None
    evaluator_id: str = ""
    kind: str = ""
    document: dict | None = None
    documents: list[dict] | None = None
    record_provenance: bool = True
    grading: str = "none"

    def as_dict(self) -> dict:
        return {
            "line": self.line,
            "repo": self.repo,
            "ref": self.ref,
            "commit": self.commit,
            "descriptor_sha256": self.descriptor_sha256,
            "package_name": self.package_name,
            "installed_version": self.installed_version,
            "exit_code": self.exit_code,
            "outcome": self.outcome,
        }


# Appended to a refusal of the evaluators file. The grammar sentence names the
# expected input; the example and the check command are the next useful move.
_LINE_HINT = (
    "Expected <owner>/<repo>@<vX.Y.Z-or-commit>/<path>.json, "
    "for example acme/widgets@v1.2.3/evaluator.json. "
    "Next: python -m capability_verifier.evaluators check --lines FILE"
)


def parse_lines(text: str) -> list[Declaration]:
    """Declaration lines in ``text``. Blank lines and ``#`` comments are ignored."""
    found = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = LINE.fullmatch(line)
        if match is None or any(part in {".", ".."} for part in match["path"].split("/")):
            raise Refusal(
                f"{line!r} is not a declaration line "
                "<owner>/<repo>@<vX.Y.Z-or-commit>/<path>.json. " + _LINE_HINT
            )
        found.append(Declaration(line=line, **match.groupdict()))
    return found


def resolve_ref(declaration: Declaration, *, resolve=None, run=None) -> str:
    """The commit a declaration ref names. A 40-hex ref is used as it is."""
    resolve = resolve_tag if resolve is None else resolve
    run = subprocess.run if run is None else run
    if _SHA.fullmatch(declaration.ref):
        return declaration.ref
    try:
        commit = resolve(declaration.repository, declaration.ref)
    except (SystemExit, subprocess.SubprocessError, OSError) as exc:
        raise Refusal(
            f"{declaration.repository} tag {declaration.ref} did not resolve: {exc}"
        ) from exc
    if not _SHA.fullmatch(commit or ""):
        raise Refusal(f"{declaration.repository} tag {declaration.ref} did not peel to a commit")
    if _branch_named(declaration.repository, declaration.ref, run):
        raise Refusal(
            f"{declaration.repository} has a branch named {declaration.ref}; "
            "a declaration ref must name a tag, not a branch"
        )
    return commit


def _branch_named(repository: str, name: str, run) -> bool:
    url = f"https://github.com/{repository}.git"
    completed = run(
        ["git", "ls-remote", url, f"refs/heads/{name}"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if getattr(completed, "returncode", 1) != 0:
        detail = (getattr(completed, "stderr", "") or "").strip()
        raise Refusal(f"could not list branches of {repository}: {detail or 'ls-remote failed'}")
    return bool((getattr(completed, "stdout", "") or "").strip())


def fetch_bytes(url: str) -> bytes:
    """GET ``url``. HTTP 404 raises :class:`NotFound`."""
    try:
        with urllib.request.urlopen(url, timeout=60) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise NotFound(url) from exc
        raise Refusal(f"{url} returned HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise Refusal(f"could not fetch {url}: {exc.reason}") from exc


def load_object(payload: str | bytes) -> dict:
    """Parse a JSON object, refusing duplicate keys at every level."""

    def pairs(items):
        obj = {}
        for key, value in items:
            if key in obj:
                raise DuplicateKey(key)
            obj[key] = value
        return obj

    if isinstance(payload, bytes):
        try:
            payload = payload.decode("utf-8")
        except UnicodeError as exc:
            raise Refusal("document is not UTF-8") from exc
    try:
        value = json.loads(payload, object_pairs_hook=pairs)
    except DuplicateKey as exc:
        raise Refusal(f"duplicate key {exc.key!r}") from exc
    except json.JSONDecodeError as exc:
        raise Refusal(f"not JSON ({exc})") from exc
    if not isinstance(value, dict):
        raise Refusal("expected a JSON object")
    return value


def accept_result_format(declared: str, produced: str) -> None:
    """The produced format equals the descriptor, and its major is supported.

    This is the only place that decides whether a result format is acceptable.
    """
    if not isinstance(declared, str) or not isinstance(produced, str) or produced != declared:
        raise Refusal(f"result format {produced!r} is not the declared {declared!r}")
    major = _format_major(produced)
    if major not in SUPPORTED_MAJORS:
        raise Refusal(f"result format major {major!r} is not supported")


def _format_major(value: str) -> int | None:
    _prefix, _sep, version = value.rpartition("/")
    head = version.split(".", 1)[0]
    if head.isdigit():
        return int(head)
    return None


def _contract() -> Declaration:
    found = parse_lines(CONTRACT)
    if len(found) != 1:
        raise Refusal("the evaluator contract must be one declaration line")
    return found[0]


def _schema_relative(path: str) -> str:
    prefix = "schema/"
    if not path.startswith(prefix):
        raise Refusal(f"{path} is not a schema path")
    return path[len(prefix) :]


def _registry(owner: str, repo: str, commit: str, fetch) -> Registry:
    """Resolve schema ``$id`` values to the pinned raw files."""
    prefix = f"https://github.com/{owner}/{repo}/schema/"
    raw_root = f"https://raw.githubusercontent.com/{owner}/{repo}/{commit}/schema/"

    def retrieve(uri: str):
        if not uri.startswith(prefix):
            raise Unretrievable(f"no schema for {uri}")
        relative = uri[len(prefix) :]
        if not relative or any(part in {".", ".."} for part in relative.split("/")):
            raise Unretrievable(relative)
        try:
            payload = fetch(raw_root + relative)
        except NotFound as exc:
            raise Unretrievable(exc.url) from exc
        try:
            document = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise Unretrievable(relative) from exc
        return Resource.from_contents(document, default_specification=DRAFT202012)

    return Registry(retrieve=retrieve)


def _read_schema(owner: str, repo: str, commit: str, relative: str, fetch) -> dict:
    url = f"https://raw.githubusercontent.com/{owner}/{repo}/{commit}/schema/{relative}"
    try:
        payload = fetch(url)
    except NotFound as exc:
        raise Refusal(f"schema {relative} was not found") from exc
    try:
        document = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise Refusal(f"schema {relative} is not JSON") from exc
    if not isinstance(document, dict):
        raise Refusal(f"schema {relative} is not an object")
    return document


def validate_descriptor(document: dict, schema: dict, registry: Registry) -> None:
    """Refuse a descriptor the pinned schema rejects, or a kind with no placer."""
    try:
        jsonschema.Draft202012Validator(schema, registry=registry).validate(document)
    except jsonschema.ValidationError as exc:
        raise Refusal(
            f"descriptor does not match the implementation schema: {exc.message}"
        ) from exc
    kind = document.get("kind")
    if kind not in PLACERS:
        raise Refusal(f"unknown kind {kind!r}")


def _accept_result(document: dict, descriptor: dict, schema: dict, registry: Registry) -> None:
    try:
        jsonschema.Draft202012Validator(schema, registry=registry).validate(document)
    except jsonschema.ValidationError as exc:
        raise Refusal(f"result does not match the evaluator-result schema: {exc.message}") from exc
    evaluator = document.get("evaluator")
    if not isinstance(evaluator, dict):
        raise Refusal("result has no evaluator object")
    if evaluator.get("id") != descriptor["id"]:
        raise Refusal(f"result evaluator id {evaluator.get('id')!r} is not {descriptor['id']!r}")
    if evaluator.get("kind") != descriptor["kind"]:
        raise Refusal(
            f"result evaluator kind {evaluator.get('kind')!r} is not {descriptor['kind']!r}"
        )
    accept_result_format(descriptor.get("result"), document.get("format"))
    # The schema cannot require unique trial indexes, or reject 1 and 1.0 as the
    # same index. The loader refuses both. Duplicate object keys are refused by
    # load_object, which is what reads this result.
    repeated = collect.repeated_advisory_index(document)
    if repeated:
        raise Refusal(repeated)


@dataclass
class Prepared:
    declaration: Declaration
    commit: str
    digest: str
    document: dict
    registry: Registry
    result_schema: dict


def prepare(
    text: str,
    *,
    fetch=None,
    resolve=None,
    run=None,
    injected: dict[str, bytes] | None = None,
) -> list[Prepared]:
    """Parse, resolve, fetch, and validate. Nothing is installed."""
    fetch = fetch_bytes if fetch is None else fetch
    resolve = resolve_tag if resolve is None else resolve
    run = subprocess.run if run is None else run
    declarations = parse_lines(text)
    if not declarations:
        return []
    pin = _contract()
    commit = resolve_ref(pin, resolve=resolve, run=run)
    pinned_tag, pinned_commit = _PINNED_CONTRACT
    if pin.ref == pinned_tag and commit != pinned_commit:
        raise Refusal(f"{pin.repository} tag {pin.ref} is {commit}, not {pinned_commit}")
    registry = _registry(pin.owner, pin.repo, commit, fetch)
    implementation = _read_schema(pin.owner, pin.repo, commit, _schema_relative(pin.path), fetch)
    result_schema = _read_schema(pin.owner, pin.repo, commit, RESULT_SCHEMA, fetch)
    prepared = []
    for declaration in declarations:
        resolved = resolve_ref(declaration, resolve=resolve, run=run)
        raw = _descriptor_bytes(declaration, resolved, fetch, injected)
        document = load_object(raw)
        validate_descriptor(document, implementation, registry)
        prepared.append(
            Prepared(
                declaration=declaration,
                commit=resolved,
                digest=hashlib.sha256(raw).hexdigest(),
                document=document,
                registry=registry,
                result_schema=result_schema,
            )
        )
    _refuse_two_graders(prepared)
    return prepared


def _refuse_two_graders(prepared: list[Prepared]) -> None:
    """At most one ``grading: robot`` descriptor. Nothing has been installed."""
    graders = [item for item in prepared if item.document.get("grading") == "robot"]
    if len(graders) < 2:
        return
    lines = "; ".join(item.declaration.line for item in graders)
    raise Refusal(f"at most one grading evaluator per run: {lines}")


def _descriptor_bytes(declaration: Declaration, commit: str, fetch, injected) -> bytes:
    if injected is not None and declaration.line in injected:
        return injected[declaration.line]
    url = (
        f"https://raw.githubusercontent.com/{declaration.owner}/"
        f"{declaration.repo}/{commit}/{declaration.path}"
    )
    try:
        return fetch(url)
    except NotFound as exc:
        raise Refusal(f"{url} was not found") from exc


def install(prepared: Prepared, work: Path, run=None) -> str:
    """Create the virtual environment, install the commit, and return its version."""
    run = subprocess.run if run is None else run
    declaration = prepared.declaration
    descriptor = prepared.document
    venv = work / descriptor["id"] / ".venv"
    created = run(
        ["uv", "venv", "--python", descriptor["runtime"]["python"], str(venv)],
        capture_output=True,
        text=True,
        timeout=600,
    )
    if created.returncode != 0:
        detail = (created.stderr or created.stdout or "").strip()
        raise Refusal(f"could not create the virtual environment: {detail}")
    env = os.environ.copy()
    env.pop("SETUPTOOLS_SCM_PRETEND_VERSION", None)
    if declaration.tag:
        env["SETUPTOOLS_SCM_PRETEND_VERSION"] = declaration.ref.removeprefix("v")
    url = f"git+https://github.com/{declaration.repository}@{prepared.commit}"
    installed = run(
        ["uv", "pip", "install", "--python", str(venv), url],
        capture_output=True,
        text=True,
        env=env,
        timeout=600,
    )
    if installed.returncode != 0:
        detail = (installed.stderr or installed.stdout or "").strip()
        raise Refusal(f"could not install {declaration.repository}@{prepared.commit}: {detail}")
    return _installed_version(venv, descriptor["package"]["name"], prepared.commit)


def _installed_version(venv: Path, package: str, commit: str) -> str:
    wanted = _normalise_name(package)
    matches = []
    for dist in venv.glob("**/*.dist-info"):
        if not dist.is_dir():
            continue
        meta = _metadata(dist / "METADATA")
        if meta and _normalise_name(meta.get("Name", "")) == wanted:
            matches.append((dist, meta))
    if not matches:
        raise Refusal(f"installed distribution name is not {package}")
    dist, meta = matches[0]
    direct_path = dist / "direct_url.json"
    if not direct_path.is_file():
        raise Refusal("direct_url.json does not record the commit")
    try:
        direct = json.loads(direct_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise Refusal("direct_url.json is not readable JSON") from exc
    recorded = direct.get("vcs_info", {}).get("commit_id") if isinstance(direct, dict) else None
    if recorded != commit:
        raise Refusal(f"direct_url.json records {recorded}, not {commit}")
    version = meta.get("Version")
    if not isinstance(version, str) or not version:
        raise Refusal("the installed distribution has no version")
    return version


def _normalise_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _metadata(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    fields: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not raw or raw[:1].isspace() or ":" not in raw:
            continue
        key, value = raw.split(":", 1)
        fields.setdefault(key, value.strip())
    return fields


def _given(evidence: Path, media_dir: Path | None, result: Path) -> dict[str, str | None]:
    media = None
    if media_dir is not None and (media_dir / "media.json").is_file():
        media = str(media_dir)
    return {
        "evidence_manifest": str(evidence),
        "media_dir": media,
        "result": str(result),
    }


def _expand(arguments: list, values: dict[str, str | None]) -> list[str]:
    rendered = []
    for item in arguments:
        if isinstance(item, str):
            rendered.append(_fill(item, values))
        elif isinstance(item, dict) and values.get(item.get("if")):
            rendered.extend(_fill(part, values) for part in item["then"])
    return rendered


def _fill(text: str, values: dict[str, str | None]) -> str:
    def replace(match: re.Match) -> str:
        name = match.group(1)
        value = values.get(name)
        if not value:
            raise Refusal(f"{{{name}}} was not given")
        return value

    return _TOKEN.sub(replace, text)


def _last_line(stderr: str) -> str:
    lines = [line.strip() for line in (stderr or "").splitlines() if line.strip()]
    return lines[-1] if lines else "the evaluator wrote no result"


def _argparse_usage(stderr: str) -> bool:
    """True when stderr is an argparse usage error (``usage:`` … ``error:``).

    A mapped refusal must not swallow that. Argparse exits 2 for a bad argument,
    and a descriptor may map 2 to refused.
    """
    text = stderr or ""
    usage = text.find("usage:")
    return usage >= 0 and "error:" in text[usage:]


def _cited_advisory_details(document: dict, result_path: Path, report_dir: Path | None) -> None:
    """Check an advisory details file under ``out/<id>`` and copy it when asked.

    A bad or missing file is a refusal of this evaluator only. The message names
    the file. A good file is copied byte-for-byte when ``report_dir`` is set.
    """
    evaluator = document.get("evaluator")
    if not isinstance(evaluator, dict) or evaluator.get("kind") != "advisory":
        return
    cited = collect._details_citation(document)
    uri = cited.get("uri") if isinstance(cited, dict) else None
    name = uri if isinstance(uri, str) and uri else "details file"
    exports: dict[str, bytes] = {}
    try:
        collect._take_details_file(result_path, document, result_path.parent, exports)
        if report_dir is not None and exports:
            collect._write_thresholds(report_dir, exports)
    except OSError as exc:
        raise collect.DetailsCitationError(f"unreadable: {name} ({exc.strerror or exc})") from exc
    except collect.ThresholdCitationError as exc:
        raise collect.DetailsCitationError(str(exc)) from exc


def execute(
    prepared: Prepared,
    *,
    evidence: Path,
    media_dir: Path | None,
    out: Path,
    work: Path,
    timeout: float,
    run=None,
    report_dir: Path | None = None,
) -> Record:
    """Install and run one prepared descriptor. Returns its provenance record."""
    run = subprocess.run if run is None else run
    descriptor = prepared.document
    version = install(prepared, work, run)
    result_path = _fresh_output(out, descriptor["id"]) / "result.json"
    values = _given(evidence, media_dir, result_path)
    command = [
        str(work / descriptor["id"] / ".venv" / "bin" / "python"),
        "-m",
        descriptor["entrypoint"]["module"],
        *_expand(descriptor["arguments"], values),
    ]
    base = _record(prepared, version, None, "failure")
    try:
        completed = run(command, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        stderr = exc.stderr or ""
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")
        _discard(result_path)
        note = _last_line(stderr) if stderr else f"timed out after {timeout:g} seconds"
        return _finish(base, None, "failure", note, out)
    code = completed.returncode
    stderr = completed.stderr or ""
    label = descriptor["exit_codes"].get(str(code))
    if label == "result":
        if not result_path.is_file():
            return _finish(base, code, "failure", "the result file is missing", out)
        try:
            document = load_object(result_path.read_bytes())
            _accept_result(document, descriptor, prepared.result_schema, prepared.registry)
            _cited_advisory_details(document, result_path, report_dir)
        except collect.DetailsCitationError as exc:
            _discard(result_path)
            refused = _finish(base, code, "refused", collect._advisory_reason(str(exc)), out)
            refused.record_provenance = False
            return refused
        except Refusal as exc:
            _discard(result_path)
            return _finish(base, code, "failure", str(exc), out)
        return _finish(base, code, "result", None, out, document)
    _discard(result_path)
    if label == "refused":
        if _argparse_usage(stderr):
            return _finish(base, code, "failure", _last_line(stderr), out)
        return _finish(base, code, "refused", _last_line(stderr), out)
    return _finish(base, code, "failure", _last_line(stderr), out)


def _record(prepared: Prepared, version: str | None, code: int | None, outcome: str) -> Record:
    declaration = prepared.declaration
    return Record(
        line=declaration.line,
        repo=declaration.repository,
        ref=declaration.ref,
        commit=prepared.commit,
        descriptor_sha256=prepared.digest,
        package_name=prepared.document["package"]["name"],
        installed_version=version,
        exit_code=code,
        outcome=outcome,
        evaluator_id=prepared.document["id"],
        grading=prepared.document["grading"],
        kind=prepared.document.get("kind")
        if isinstance(prepared.document.get("kind"), str)
        else "",
    )


def _finish(
    base: Record,
    code: int | None,
    outcome: str,
    note: str | None,
    out: Path,
    document: dict | None = None,
) -> Record:
    base.exit_code = code
    base.outcome = outcome
    base.note = note
    base.document = document
    if note:
        target = out / base.evaluator_id
        target.mkdir(parents=True, exist_ok=True)
        (target / "note.txt").write_text(note + "\n", encoding="utf-8")
    return base


def _discard(path: Path) -> None:
    if path.is_file():
        path.unlink()


def _fresh_output(out: Path, evaluator_id: str) -> Path:
    """Replace ``out/<id>`` with an empty directory before one evaluator runs.

    ``id`` is the descriptor's slug, one path segment. A symlink at that path
    is unlinked and not followed. A real directory is removed. The path is
    refused unless it is directly under ``out``.
    """
    if (
        not isinstance(evaluator_id, str)
        or evaluator_id in {"", ".", ".."}
        or "/" in evaluator_id
        or "\\" in evaluator_id
        or "\x00" in evaluator_id
    ):
        raise Refusal(f"{evaluator_id!r} is not a directory directly under the output")
    out.mkdir(parents=True, exist_ok=True)
    root = out.resolve()
    target = out / evaluator_id
    if target.parent.resolve() != root:
        raise Refusal(f"{evaluator_id!r} is not a directory directly under the output")
    if target.is_symlink():
        target.unlink()
    elif target.is_dir():
        if target.resolve().parent != root:
            raise Refusal(f"{evaluator_id!r} is not a directory directly under the output")
        shutil.rmtree(target)
    elif target.exists():
        target.unlink()
    target.mkdir()
    if target.is_symlink() or target.resolve().parent != root:
        raise Refusal(f"{evaluator_id!r} is not a directory directly under the output")
    return target


def _refuse_result_token(arguments) -> None:
    """``{result}`` is one file. A scenario run never receives it."""
    for item in arguments or []:
        texts = [item] if isinstance(item, str) else list(item.get("then") or [])
        for text in texts:
            if isinstance(text, str) and re.search(r"\{result\}", text):
                raise Refusal("{result} is never used on a scenario")


def _scenario_values(
    evidence: Path, result_dir: Path, **extra: str | None
) -> dict[str, str | None]:
    values: dict[str, str | None] = {
        "evidence_manifest": str(evidence),
        "result_dir": str(result_dir),
        "result": None,
        "media_dir": None,
        "thresholds": None,
        "world": None,
        "identity": None,
    }
    values.update(extra)
    return values


def _scenario_results(directory: Path) -> list[tuple[Path, dict]]:
    """Per-trial result files. ``thresholds.json`` and other files are not results."""
    found = []
    if not directory.is_dir():
        return found
    for path in sorted(directory.rglob("*.json")):
        if path.name == "thresholds.json" or not path.is_file() or path.is_symlink():
            continue
        document = load_object(path.read_bytes())
        fmt = document.get("format")
        if isinstance(fmt, str) and _RESULT_FORMAT.fullmatch(fmt):
            found.append((path, document))
    return found


def _run_process(
    prepared: Prepared,
    command: list[str],
    result_dir: Path,
    *,
    timeout: float,
    run,
    out: Path,
    version: str,
) -> Record:
    """Run one scenario process and validate every result file it wrote."""
    descriptor = prepared.document
    base = _record(prepared, version, None, "failure")
    try:
        completed = run(command, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        stderr = exc.stderr or ""
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")
        note = _last_line(stderr) if stderr else f"timed out after {timeout:g} seconds"
        return _finish(base, None, "failure", note, out)
    code = completed.returncode
    stderr = completed.stderr or ""
    label = descriptor["exit_codes"].get(str(code))
    if label == "result":
        try:
            found = _scenario_results(result_dir)
            if not found:
                return _finish(base, code, "failure", "the result file is missing", out)
            documents = []
            for _path, document in found:
                _accept_result(document, descriptor, prepared.result_schema, prepared.registry)
                documents.append(document)
        except Refusal as exc:
            return _finish(base, code, "failure", str(exc), out)
        record = _finish(base, code, "result", None, out)
        record.documents = documents
        record.document = documents[0]
        return record
    if label == "refused":
        if _argparse_usage(stderr):
            return _finish(base, code, "failure", _last_line(stderr), out)
        return _finish(base, code, "refused", _last_line(stderr), out)
    return _finish(base, code, "failure", _last_line(stderr), out)


def _media_ready(descriptor: dict, media_dir: Path | None, world: Path | None) -> bool:
    return (
        isinstance(descriptor.get("media"), dict)
        and media_dir is not None
        and (media_dir / "media.json").is_file()
        and world is not None
    )


def _execute_scenario(
    prepared: Prepared,
    *,
    evidence: Path,
    media_dir: Path | None,
    out: Path,
    work: Path,
    timeout: float,
    run,
    phase: str,
    specs_root: Path | None = None,
    worlds_root: Path | None = None,
    thresholds: Path | None = None,
) -> Record:
    """Execute the declared directory-result protocol, without computing any limits.

    Resource placeholders are caller inputs. Missing mandatory inputs refuse before
    package installation; the verifier never synthesizes them from a robot profile.
    """
    descriptor = prepared.document
    stages = [("trial", descriptor)] if phase in {"trial", "both"} else []
    if phase in {"media", "both"} and isinstance(descriptor.get("media"), dict):
        if media_dir is not None:
            stages.append(("media", descriptor["media"]))
        elif phase == "media":
            raise Refusal("media phase requires --media-dir")
    if not stages:
        raise Refusal("no declared execution stage for the supplied inputs")
    calls = []
    for stage, spec in stages:
        name = descriptor["id"] if stage == "trial" else descriptor["id"] + "-media"
        result_dir = out / name
        values = _scenario_values(
            evidence,
            result_dir,
            thresholds=str(thresholds) if thresholds is not None else None,
            specs_root=str(specs_root) if specs_root is not None else None,
            worlds_root=str(worlds_root) if worlds_root is not None else None,
            media_dir=str(media_dir) if media_dir is not None else None,
            identity=f"git+https://github.com/{prepared.declaration.repository}@{prepared.commit}",
        )
        _refuse_result_token(spec.get("arguments"))
        args = _expand(spec["arguments"], values)
        module = spec["entrypoint"]["module"] if stage == "trial" else spec["module"]
        calls.append((name, module, args))
    version = install(prepared, work, run)
    combined = None
    documents = []
    for name, module, args in calls:
        result_dir = _fresh_output(out, name)
        record = _run_process(
            prepared,
            [str(work / descriptor["id"] / ".venv" / "bin" / "python"), "-m", module, *args],
            result_dir,
            timeout=timeout,
            run=run,
            out=out,
            version=version,
        )
        if record.outcome != "result":
            return record
        documents.extend(record.documents or [])
        combined = record
    combined.documents = documents
    return combined


def _attach_scenario(bundle: dict, documents: list[dict]) -> None:
    """Append scenario results to the trial the report already reads them on."""
    if not isinstance(bundle.get("results"), list):
        raise Refusal("bundle is missing results")
    by_id = {
        result["id"]: result
        for result in bundle["results"]
        if isinstance(result, dict) and isinstance(result.get("id"), str)
    }
    for document in documents:
        scenario = document.get("scenario") if isinstance(document, dict) else None
        trial_id = scenario.get("trial_id") if isinstance(scenario, dict) else None
        result = by_id.get(trial_id)
        if result is None:
            continue
        entries = result.get("evaluator_results")
        if entries is None:
            entries = []
            result["evaluator_results"] = entries
        if not isinstance(entries, list):
            raise Refusal(f"result {trial_id!r} evaluator_results is not a list")
        entries.append(document)


PLACERS["scenario"] = _attach_scenario


def route_lines(
    text: str, evidence: Path, *, fetch=None, resolve=None, run=None, injected=None
) -> str:
    """Only explicit declarations select execution. There is no fallback evaluator."""
    prepared = prepare(text, fetch=fetch, resolve=resolve, run=run, injected=injected)
    load_object(evidence.read_bytes())
    return "declared" if prepared else "skip"


def run_lines(
    text: str,
    *,
    evidence: Path,
    out: Path,
    media_dir: Path | None = None,
    bundle: Path | None = None,
    report_dir: Path | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    work: Path | None = None,
    fetch=None,
    resolve=None,
    run=None,
    injected: dict[str, bytes] | None = None,
    kind: str | None = None,
    phase: str = "both",
    specs_root: Path | None = None,
    worlds_root: Path | None = None,
    thresholds: Path | None = None,
) -> list[Record]:
    """Run selected declarations with explicit caller resources, never implicit checks.

    ``kind`` limits execution, but descriptor validation sees the whole list.
    Catalog roots and thresholds are passed unchanged; missing required tokens refuse.
    """
    if phase not in PHASES:
        raise Refusal(f"scenario phase {phase!r} is not trial, media, or both")
    if kind is not None and kind not in PLACERS:
        raise Refusal(f"unknown kind {kind!r}")
    fetch = fetch_bytes if fetch is None else fetch
    resolve = resolve_tag if resolve is None else resolve
    run = subprocess.run if run is None else run
    prepared = prepare(text, fetch=fetch, resolve=resolve, run=run, injected=injected)
    selected = [item for item in prepared if kind is None or item.document.get("kind") == kind]
    out.mkdir(parents=True, exist_ok=True)
    workspace = work or (out / "work")
    records = []
    for item in selected:
        if item.document.get("kind") == "scenario":
            records.append(
                _execute_scenario(
                    item,
                    evidence=evidence,
                    media_dir=media_dir,
                    out=out,
                    work=workspace,
                    timeout=timeout,
                    run=run,
                    phase=phase,
                    specs_root=specs_root,
                    worlds_root=worlds_root,
                    thresholds=thresholds,
                )
            )
            continue
        if phase == "media":
            continue
        records.append(
            execute(
                item,
                evidence=evidence,
                media_dir=media_dir,
                out=out,
                work=workspace,
                timeout=timeout,
                run=run,
                report_dir=report_dir,
            )
        )
    _write_provenance(out, records)
    if bundle is not None:
        _place(bundle, records)
    return records


def _write_provenance(out: Path, records: list[Record]) -> None:
    payload = [record.as_dict() for record in records]
    (out / "evaluators-provenance.json").write_text(
        json.dumps(payload, indent=2) + "\n", encoding="utf-8"
    )
    for record in records:
        provenance = _scenario_provenance(record)
        if provenance is not None:
            document = {
                "format": collect.SCENARIO_PROVENANCE_FORMAT,
                "evaluator": {"id": record.evaluator_id},
                "provenance": provenance,
            }
            name = record.evaluator_id + collect.SCENARIO_PROVENANCE_SUFFIX
            (out / name).write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


def _scenario_provenance(record: Record) -> dict | None:
    """A declared Scenario line's resolved pin, or None when it never installed.

    It leaves out the exit code and the outcome, which differ between the trial and the
    media job, so both jobs write the same record.
    """
    if record.kind != "scenario" or not isinstance(record.installed_version, str):
        return None
    payload = record.as_dict()
    payload = {name: payload[name] for name in collect._SCENARIO_PROVENANCE_FIELDS}
    try:
        return collect.scenario_provenance_record(payload, f"scenario {record.evaluator_id}")
    except collect.ScenarioProvenanceError as exc:
        raise Refusal(str(exc)) from exc


def _advisory_provenance(record: Record) -> dict:
    """The record dict, refused when repo, ref, or commit would fail the Reporter."""
    payload = record.as_dict()
    repo, ref, commit = payload.get("repo"), payload.get("ref"), payload.get("commit")
    if not isinstance(repo, str) or _PROVENANCE_REPO.fullmatch(repo) is None:
        raise Refusal(f"advisory provenance repo {repo!r} is not owner/name")
    if not isinstance(ref, str) or (
        _PROVENANCE_TAG.fullmatch(ref) is None and _SHA.fullmatch(ref) is None
    ):
        raise Refusal(f"advisory provenance ref {ref!r} is not a tag or commit")
    if not isinstance(commit, str) or _SHA.fullmatch(commit) is None:
        raise Refusal(f"advisory provenance commit {commit!r} is not 40 lowercase hex")
    return payload


def _place(bundle_path: Path, records: list[Record]) -> None:
    bundle = load_object(bundle_path.read_text(encoding="utf-8"))
    for record in records:
        if record.kind == "scenario":
            if record.outcome != "result" or not record.documents:
                raise Refusal(
                    f"declared evaluator {record.evaluator_id}: {record.outcome}: "
                    f"{record.note or 'no result'}"
                )
            # Stored grading results are contract data, not a built-in evaluator.
            if record.documents:
                _attach_scenario(bundle, record.documents)
            provenance = _scenario_provenance(record)
            if provenance is not None:
                collect._attach_scenario_provenance(bundle, record.evaluator_id, provenance)
            continue
        if record.kind == "advisory" and record.record_provenance:
            collect._attach_advisory_provenance(
                bundle, record.evaluator_id, _advisory_provenance(record)
            )
        document = record.document
        if document is not None:
            placer = PLACERS.get(record.kind)
            if placer is None:
                raise Refusal(f"unknown kind {record.kind!r}")
            placer(bundle, [document])
            continue
        if record.outcome not in {"refused", "failure"}:
            continue
        if record.kind == "advisory":
            # note is the last non-empty stderr line the loader kept, if any.
            collect._attach_advisory_not_run(
                bundle,
                record.evaluator_id,
                record.outcome,
                record.note or "no result",
            )
            continue
        raise Refusal(
            f"declared evaluator {record.evaluator_id}: {record.outcome}: {record.note or 'no result'}"
        )
    bundle_path.write_text(json.dumps(bundle, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m capability_verifier.evaluators",
        description=(
            "Validate and run evaluators from declaration lines "
            "<owner>/<repo>@<vX.Y.Z-or-commit>/<path>.json."
        ),
    )
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="resolve and validate; do not install")
    check.add_argument("--lines", type=Path, required=True, help="declaration lines")
    route = commands.add_parser(
        "route",
        help="print declared or skip for a scenario declaration; do not install",
    )
    route.add_argument("--lines", type=Path, required=True, help="declaration lines")
    route.add_argument("--evidence-manifest", type=Path, required=True)
    run = commands.add_parser("run", help="validate, install, and run")
    run.add_argument("--lines", type=Path, required=True, help="declaration lines")
    run.add_argument("--evidence-manifest", type=Path, required=True)
    run.add_argument(
        "--kind",
        choices=sorted(PLACERS),
        help="execute only descriptors of this kind; the grading check still sees every line",
    )
    run.add_argument(
        "--phase",
        choices=PHASES,
        default="both",
        help="scenario trial, media, or both (default both)",
    )
    run.add_argument(
        "--media-dir",
        type=Path,
        help="used only when this directory contains media.json",
    )
    run.add_argument("--out", type=Path, required=True)
    run.add_argument(
        "--work",
        type=Path,
        help="scratch directory for the install and the thresholds file (default: OUT/work)",
    )
    run.add_argument(
        "--specs-root",
        type=Path,
        help=(
            "the scenario catalog the caller fetched (tools/fetch_hallway_specs.py writes "
            ".specs-hallway); absent roots are not supplied"
        ),
    )
    run.add_argument("--worlds-root", type=Path, help="caller-provided world catalog")
    run.add_argument("--thresholds", type=Path, help="explicit caller input; never computed here")
    run.add_argument("--bundle", type=Path, help="verified bundle manifest to attach results to")
    run.add_argument(
        "--report-dir",
        type=Path,
        help="copy each verified advisory details file next to the report",
    )
    run.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help=f"seconds to wait for one evaluator (default {DEFAULT_TIMEOUT})",
    )
    args = parser.parse_args(argv)
    try:
        text = args.lines.read_text(encoding="utf-8")
        if args.command == "check":
            found = prepare(text)
            print(f"{len(found)} declaration(s) validated")
            return 0
        if args.command == "route":
            print(route_lines(text, args.evidence_manifest))
            return 0
        records = run_lines(
            text,
            evidence=args.evidence_manifest,
            out=args.out,
            media_dir=args.media_dir,
            bundle=args.bundle,
            report_dir=args.report_dir,
            timeout=args.timeout,
            work=args.work,
            kind=args.kind,
            phase=args.phase,
            specs_root=args.specs_root,
            worlds_root=args.worlds_root,
            thresholds=args.thresholds,
        )
    except Refusal as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    for record in records:
        print(f"{record.evaluator_id}: {record.outcome}")
    if any(
        record.outcome in {"failure", "refused"} and record.record_provenance for record in records
    ):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
