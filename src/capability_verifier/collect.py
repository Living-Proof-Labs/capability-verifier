# SPDX-License-Identifier: Apache-2.0
"""Append evaluator result documents onto a bundle.

Each file whose ``format`` is ``livingproof-evaluator-result/1.*`` is appended
whole to the trial named by ``scenario.trial_id``. Documents are not merged
with each other. The report groups them by ``evaluator.id``.

A result whose ``evaluator.kind`` is ``integrity`` is run-level. It is appended
once to the ``evaluator_results`` list of the first trial result of the
assessment run whose ``run_id`` is its ``integrity.run.id``, the same list every
other evaluator's results are in (#329). A result whose run id names no
assessment run attaches to no run. More than one integrity evaluator per run is kept. A failed integrity result
that names an assessment run marks each assessment run ``INCONCLUSIVE`` and never
changes the robot grade; one that names no assessment run changes no run.

A result whose ``evaluator.kind`` is ``advisory`` is stored at
``assessment.advisory_results[<evaluator.id>]``. The value is that result
document. Advisory results never grade, and they never change
integrity results or any run conclusion. The loader
also stores ``assessment.advisory_provenance[<id>]`` for each advisory record,
and ``assessment.advisory_not_run[<id>]`` when that record failed or was
refused. A bundle with no advisory evaluator has none of those three keys.

A declared Scenario line runs in the trial job, away from this collection. The loader
writes ``<evaluator id>.scenario-provenance.json`` beside the scenario results it
uploads, and the collector stores that record at
``assessment.scenario_provenance[<evaluator id>]``: ``line``, ``repo``, ``ref``,
``commit``, ``descriptor_sha256``, ``package_name`` and ``installed_version``. The trial
and media jobs write the same record, which is stored once; two different records for
one evaluator fail the collection. The record does not grade. A bundle with no declared
Scenario line has no ``scenario_provenance``.

An advisory result may cite ``advisory.details_file``. The file at that
relative path is copied into the report output, and its SHA-256 has to match
the citation. A missing file, different bytes, a substituted path, or a path
outside the contract fails the collection. The manifest is left unchanged
when that happens.

Collecting result files never invents a missing-integrity record. The loader
stores ``assessment.integrity_not_run`` when a declared integrity evaluator
fails or is refused. That record marks each assessment run ``INCONCLUSIVE``.
The collector writes no text into the report files (#320).

A result that cites ``thresholds.json`` keeps that input reference. The file
at the cited path is copied into the report output, and its SHA-256 has to
match the citation. A missing file, different bytes, or a different path
fails the collection. The manifest is left unchanged when that happens.

The command prints, per evaluator, how many documents it appended and how many it
skipped because their trial is not in this bundle (another configuration). A
bundle with trials that saw trial-result files but appended none fails, naming
the artifact pattern in ``EVALUATOR_RESULTS_PATTERN``. An empty download, or
only run-level (integrity or advisory) results, succeeds: no Scenario card is
invented. A bundle with no trials (a "not supported" run) has nothing to append.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path, PurePosixPath

RESULT_FORMAT = re.compile(r"^livingproof-evaluator-result/1\.\d+\.\d+$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
SCENARIO_PROVENANCE_FORMAT = "livingproof-scenario-provenance/1.0.0"
_SCENARIO_PROVENANCE_FAMILY = "livingproof-scenario-provenance/"
SCENARIO_PROVENANCE_SUFFIX = ".scenario-provenance.json"
_EVALUATOR_ID = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
_TAG = re.compile(r"^v(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)$")
_COMMIT = re.compile(r"^[0-9a-f]{40}$")
_SCENARIO_PROVENANCE_FIELDS = (
    "line",
    "repo",
    "ref",
    "commit",
    "descriptor_sha256",
    "package_name",
    "installed_version",
)
# Characters the Reporter rejects in an advisory not-run reason.
_BAD_REASON = re.compile(r"[<>\x00-\x1f\x7f-\x9f\u2028\u2029]")
_REASON_LIMIT = 2000
# Control, bidi and markup characters refused in scenario provenance free text.
_BAD_PROVENANCE_TEXT = re.compile(
    r"[<>\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2028\u2029\u2066-\u2069]"
)
_PROVENANCE_TEXT_LIMIT = 2000
_BIDI_CHARS = frozenset(
    chr(c) for c in (0x061C, 0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A))
)
_THRESHOLDS_NAME = "thresholds.json"
# Contract rule for advisory.details_file.uri. The schema states it; the
# collector applies it again because a result file is not re-validated here.
_DETAILS_URI = re.compile(r"^[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*\.(?:json|txt)$")
_DETAILS_URI_MAX = 256
_MEDIA_PREFIX = "media/"  # where the scenario media job cites its thresholds.json
PROBLEMS_FILE = "evaluator-result-problems.txt"


class ThresholdCitationError(ValueError):
    """The cited thresholds.json is missing, altered, or a different path."""


class ThresholdMissingError(ThresholdCitationError):
    """The cited thresholds.json is not among the results (``relative`` is the cited path)."""

    def __init__(self, message: str, relative: str):
        super().__init__(message)
        self.relative = relative


class DetailsCitationError(ValueError):
    """The cited advisory details file is missing, altered, or a different path."""


class AdvisoryResultError(ValueError):
    """An advisory result breaks a rule the schema cannot express."""


class ScenarioProvenanceError(ValueError):
    """A scenario provenance record is malformed, or two records for one id differ."""


def collect(
    bundle: dict,
    directory: Path,
    report_dir: Path | None = None,
    counts: dict | None = None,
) -> dict:
    """Append this bundle's result documents. ``bundle`` is updated.

    A document whose ``scenario.trial_id`` is not one of this bundle's results
    belongs to another configuration. It is left untouched. Documents that do
    match are appended whole and are not merged with each other.

    An integrity result has no trial id. It is appended to the ordinary
    ``evaluator_results`` list of the first trial result of the run its
    ``integrity.run.id`` names, and to no run when it names none.

    An advisory result is kept on ``assessment.advisory_results``, keyed by
    ``evaluator.id``. It does not grade. A cited ``advisory.details_file`` is
    checked against the file at that path, relative to the result file, and
    copied into ``report_dir`` when that directory is set.

    Each appended document that cites ``thresholds.json`` is checked against
    the file at that URI, relative to the result file. When ``report_dir`` is
    set, the matching bytes are copied there under the cited relative path.

    A directory with no integrity result does not store ``integrity_not_run``.
    The loader records a missing declared evaluator separately.

    A ``<id>.scenario-provenance.json`` file is stored at
    ``assessment.scenario_provenance[<id>]`` and does not grade.

    ``counts``, when given, is filled with ``{evaluator id: {"appended": n,
    "skipped": m}}``.
    """
    if not isinstance(bundle, dict) or not isinstance(bundle.get("results"), list):
        raise TypeError("bundle is missing results")
    directory = Path(directory)
    found = []
    problems: list[str] = []
    unusable: list[tuple[str, str, str]] = []  # (evaluator, file, reason)
    scenario_provenance: dict[str, dict] = {}
    if directory.is_dir():
        for path in sorted(directory.rglob("*.json")):
            if not path.is_file() or path.is_symlink():
                continue
            try:
                document = json.loads(path.read_text(encoding="utf-8"))
            except ValueError as exc:  # truncated, invalid JSON or not UTF-8
                _note(unusable, problems, path, directory, None, f"not valid JSON ({exc})")
                continue
            fmt = document.get("format") if isinstance(document, dict) else None
            if isinstance(fmt, str) and fmt.startswith(_SCENARIO_PROVENANCE_FAMILY):
                if fmt != SCENARIO_PROVENANCE_FORMAT:
                    _note(
                        unusable,
                        problems,
                        path,
                        directory,
                        document.get("evaluator"),
                        f"unrecognised scenario provenance format {fmt!r}",
                    )
                    continue
                _take_scenario_provenance(path, document, scenario_provenance)
                continue
            if (
                isinstance(document, dict)
                and isinstance(document.get("format"), str)
                and RESULT_FORMAT.fullmatch(document["format"])
            ):
                found.append((path, document))
    by_id = {}
    for result in bundle["results"]:
        if isinstance(result, dict) and isinstance(result.get("id"), str):
            by_id[result["id"]] = result
    matched = []
    integrity_docs: list[dict] = []
    advisory_docs: list[dict] = []
    trial_appended = 0
    exports: dict[str, bytes] = {}
    for path, document in found:
        evaluator = document.get("evaluator")
        name = evaluator.get("id") if isinstance(evaluator, dict) else None
        tally = (counts if counts is not None else {}).setdefault(
            name if isinstance(name, str) and name else "(no evaluator id)",
            {"appended": 0, "skipped": 0},
        )
        if _is_integrity(document):
            tally["appended"] += 1
            integrity_docs.append(document)
            continue
        if _is_advisory(document):
            problem = repeated_advisory_index(document)
            if problem:
                raise AdvisoryResultError(problem)
            _take_details_file(path, document, directory, exports)
            tally["appended"] += 1
            advisory_docs.append(document)
            continue
        scenario = document.get("scenario")
        trial_id = scenario.get("trial_id") if isinstance(scenario, dict) else None
        result = by_id.get(trial_id)
        if result is None:
            tally["skipped"] += 1
            continue
        try:
            _take_thresholds(path, document, directory, exports)
        except ThresholdMissingError as exc:
            # Only the media job's results (cited under media/) are tolerated: the document is
            # left off the report and the problem is listed. Any other missing citation fails.
            if not exc.relative.startswith(_MEDIA_PREFIX):
                raise
            _note(unusable, problems, path, directory, evaluator, str(exc))
            continue
        tally["appended"] += 1
        trial_appended += 1
        matched.append((trial_id, result, document))
    for trial_id, result, document in matched:
        entries = result.get("evaluator_results")
        if entries is None:
            entries = []
            result["evaluator_results"] = entries
        if not isinstance(entries, list):
            raise TypeError(f"result {trial_id!r} evaluator_results is not a list")
        entries.append(document)
    _attach_integrity(bundle, integrity_docs)
    _attach_advisory(bundle, advisory_docs)
    for evaluator, provenance in scenario_provenance.items():
        _attach_scenario_provenance(bundle, evaluator, provenance)
    if report_dir is not None:
        report = Path(report_dir)
        _write_thresholds(report, exports)
    # Used by main() so a run-level result cannot hide a missing trial result.
    if counts is not None:
        counts["_trial_appended"] = trial_appended
        counts["_problems"] = problems
        counts["_unusable"] = unusable
    return bundle


def _note(unusable, problems, path, directory, evaluator, reason) -> None:
    """Record a result left off the report: which file, which evaluator (if known), and why."""
    where = path.relative_to(directory).as_posix()
    if isinstance(evaluator, dict) and isinstance(evaluator.get("id"), str):
        label = f"{evaluator['id']} {evaluator.get('version') or '(no version)'}"
    else:
        label = "unknown"
    unusable.append((label, where, reason))
    problems.append(f"{where} [evaluator {label}]: {reason}")


def _citations(document: dict) -> list[dict]:
    inputs = document.get("inputs")
    if not isinstance(inputs, list):
        return []
    cited = []
    for item in inputs:
        if not isinstance(item, dict):
            continue
        uri = item.get("uri")
        if item.get("role") == "thresholds" or _file_name(uri) == _THRESHOLDS_NAME:
            cited.append(item)
    return cited


def _file_name(uri) -> str | None:
    if not isinstance(uri, str) or not uri or "\\" in uri or "://" in uri or uri.startswith("/"):
        return None
    parts = PurePosixPath(uri).parts
    if not parts or any(part in ("", ".", "..") for part in parts):
        return None
    return parts[-1]


def _take_thresholds(result_path: Path, document: dict, results_root: Path, exports: dict) -> None:
    for item in _citations(document):
        relative, data = _cited_file(result_path, item, results_root)
        previous = exports.get(relative)
        if previous is not None and previous != data:
            raise ThresholdCitationError(
                f"substituted: {relative} is cited with two different sha256 values"
            )
        exports[relative] = data


def _cited_file(result_path: Path, item: dict, results_root: Path) -> tuple[str, bytes]:
    uri = item.get("uri")
    where = result_path.name
    if not isinstance(uri, str) or not uri or "\\" in uri or "://" in uri or uri.startswith("/"):
        raise ThresholdCitationError(f"substituted: {where} cites {uri!r}, not thresholds.json")
    parts = PurePosixPath(uri).parts
    if not parts or any(part in ("", ".", "..") for part in parts) or parts[-1] != _THRESHOLDS_NAME:
        raise ThresholdCitationError(
            f"substituted: {where} cites {uri!r}, a different path than thresholds.json"
        )
    relative = "/".join(parts)
    candidate = result_path.parent.joinpath(*parts)
    try:
        candidate.relative_to(results_root)
    except ValueError:
        raise ThresholdCitationError(
            f"substituted: {where} cites {relative}, outside the results directory"
        ) from None
    if _symlink_at_or_below(candidate, results_root):
        raise ThresholdCitationError(
            f"substituted: {where} cites {relative}, which is a different path"
        )
    got = candidate.relative_to(result_path.parent).as_posix()
    if got != relative:
        raise ThresholdCitationError(
            f"substituted: {where} cites {relative}, but the file is {got}"
        )
    if not candidate.is_file():
        raise ThresholdMissingError(
            f"missing: {where} cites {relative}, and that file is not in the results", relative
        )
    data = candidate.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    cited = item.get("sha256")
    if not isinstance(cited, str) or _SHA256.fullmatch(cited) is None or digest != cited:
        raise ThresholdCitationError(
            f"altered: {relative} sha256 is {digest}, not the cited {cited!r}"
        )
    return relative, data


def _details_citation(document: dict) -> dict | None:
    payload = document.get("advisory")
    if not isinstance(payload, dict) or "details_file" not in payload:
        return None
    item = payload.get("details_file")
    if not isinstance(item, dict):
        raise DetailsCitationError("substituted: advisory.details_file is not an object")
    return item


def _take_details_file(
    result_path: Path, document: dict, results_root: Path, exports: dict
) -> None:
    item = _details_citation(document)
    if item is None:
        return
    relative, data = _cited_details(result_path, item, results_root)
    previous = exports.get(relative)
    if previous is not None and previous != data:
        raise DetailsCitationError(
            f"substituted: {relative} is cited with two different sha256 values"
        )
    exports[relative] = data


def _cited_details(result_path: Path, item: dict, results_root: Path) -> tuple[str, bytes]:
    uri = item.get("uri")
    where = result_path.name
    if (
        not isinstance(uri, str)
        or len(uri) > _DETAILS_URI_MAX
        or _DETAILS_URI.fullmatch(uri) is None
    ):
        raise DetailsCitationError(f"substituted: {where} cites {uri!r}, outside the contract")
    relative = uri
    parts = PurePosixPath(uri).parts
    candidate = result_path.parent.joinpath(*parts)
    try:
        candidate.relative_to(results_root)
    except ValueError:
        raise DetailsCitationError(
            f"substituted: {where} cites {relative}, outside the results directory"
        ) from None
    if _symlink_at_or_below(candidate, results_root):
        raise DetailsCitationError(
            f"substituted: {where} cites {relative}, which is a different path"
        )
    got = candidate.relative_to(result_path.parent).as_posix()
    if got != relative:
        raise DetailsCitationError(f"substituted: {where} cites {relative}, but the file is {got}")
    if not candidate.is_file():
        raise DetailsCitationError(
            f"missing: {where} cites {relative}, and that file is not in the results"
        )
    data = candidate.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    cited = item.get("sha256")
    if not isinstance(cited, str) or _SHA256.fullmatch(cited) is None or digest != cited:
        raise DetailsCitationError(
            f"altered: {relative} sha256 is {digest}, not the cited {cited!r}"
        )
    return relative, data


def _symlink_at_or_below(path: Path, root: Path) -> bool:
    """True when ``path`` or a directory under ``root`` is a symlink.

    Ancestors of ``root`` are not checked. A symlink at ``/tmp`` must not make
    a regular file inside a results directory look substituted.
    """
    current = path
    while True:
        if current.is_symlink():
            return True
        if current == root:
            return False
        parent = current.parent
        if parent == current:
            return True
        current = parent


def _write_thresholds(report_dir: Path, exports: dict[str, bytes]) -> None:
    planned = []
    for relative, data in exports.items():
        dest = report_dir.joinpath(*PurePosixPath(relative).parts)
        if _symlink_at_or_below(dest, report_dir):
            raise ThresholdCitationError(
                f"substituted: {relative} would replace a different path in the report"
            )
        if dest.exists() and (not dest.is_file() or dest.read_bytes() != data):
            raise ThresholdCitationError(
                f"substituted: {relative} is already a different file in the report"
            )
        planned.append((dest, data))
    for dest, data in planned:
        if dest.is_file():
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)


def _is_integrity(document: dict) -> bool:
    # Temporary until livingproof-evaluator#118 moves the INCONCLUSIVE rule to the
    # generic contract. It only routes a result with no trial id and feeds that rule.
    evaluator = document.get("evaluator")
    return isinstance(evaluator, dict) and evaluator.get("kind") == "integrity"


def _is_advisory(document: dict) -> bool:
    evaluator = document.get("evaluator")
    return isinstance(evaluator, dict) and evaluator.get("kind") == "advisory"


def _whole_index(value: object) -> int | None:
    """The integer a trial index counts as. A whole-number float is that integer.

    JSON Schema's integer type accepts ``1.0``. ``json.loads`` parses that token
    as a float, so ``1`` and ``1.0`` have to compare as the same index.
    """
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if isinstance(value, float) and not value.is_integer():
        return None
    return int(value)


def repeated_advisory_index(document: dict) -> str | None:
    """An error when an advisory result repeats a trial index, else None.

    The schema's ``uniqueItems`` rejects an identical entry. It cannot require
    the index values to be unique when the hashes differ, so the loader does.
    """
    if not _is_advisory(document):
        return None
    payload = document.get("advisory")
    if not isinstance(payload, dict):
        return None
    trials = payload.get("trials")
    if not isinstance(trials, list):
        return None
    seen: dict[int, int] = {}
    for position, trial in enumerate(trials):
        if not isinstance(trial, dict):
            continue
        index = _whole_index(trial.get("index"))
        if index is None:
            continue
        previous = seen.get(index)
        if previous is None:
            seen[index] = position
            continue
        return f"advisory/trials/{position}/index: repeats advisory/trials/{previous}/index"
    return None


_GRADED_STATUSES = frozenset({"COMPLETED", "ERROR"})


def _integrity_failed(document: dict) -> bool:
    """True only when the integrity run was judged and failed.

    A 1.2.0 INCONCLUSIVE run (no check applied) and any run status this
    collector does not recognise are not graded, so neither is a failure
    (livingproof-evaluator#38: a 1.x minor may add run statuses).
    """
    payload = document.get("integrity") if isinstance(document.get("integrity"), dict) else {}
    run = payload.get("run") if isinstance(payload.get("run"), dict) else {}
    status = run.get("test_system_status")
    if isinstance(status, str) and status not in _GRADED_STATUSES:
        return False
    if run.get("success") is False or run.get("conclusion") == "INCONCLUSIVE":
        return True
    return isinstance(status, str) and status != "COMPLETED"


def _integrity_targets(bundle: dict, run_id: object) -> list[dict]:
    """The trial results a run-level result is appended to: the run it names.

    The assessment run whose ``run_id`` is the result's ``integrity.run.id`` gets it
    once, on its first listed trial result, so the reporter reads it from the same
    list as every other evaluator's. A result whose run id names no assessment run
    attaches to no run.
    """
    results = bundle.get("results") if isinstance(bundle.get("results"), list) else []
    by_id = {
        result["id"]: result
        for result in results
        if isinstance(result, dict) and isinstance(result.get("id"), str)
    }
    assessment = bundle.get("assessment") if isinstance(bundle.get("assessment"), dict) else {}
    runs = assessment.get("runs") if isinstance(assessment.get("runs"), list) else []
    if not isinstance(run_id, str) or not run_id:
        return []
    targets: list[dict] = []
    for run in runs:
        if not isinstance(run, dict) or run.get("run_id") != run_id:
            continue
        ids = run.get("result_ids")
        first = ids[0] if isinstance(ids, list) and ids else None
        result = by_id.get(first) if isinstance(first, str) else None
        if result is not None and all(result is not seen for seen in targets):
            targets.append(result)
    return targets


def _attach_integrity(bundle: dict, documents: list[dict]) -> None:
    """Append run-level results to the ordinary ``evaluator_results`` lists.

    A failed integrity result that names an assessment run marks each assessment
    run ``INCONCLUSIVE`` and never changes the robot grade. One that names no
    assessment run changes no run.
    """
    if not documents:
        return
    assessment = bundle.get("assessment")
    runs = (
        assessment.get("runs")
        if isinstance(assessment, dict) and isinstance(assessment.get("runs"), list)
        else []
    )
    run_ids = {run.get("run_id") for run in runs if isinstance(run, dict)}
    failed = False
    for document in documents:
        payload = document.get("integrity")
        run = payload.get("run") if isinstance(payload, dict) else None
        run_id = run.get("id") if isinstance(run, dict) else None
        if isinstance(run_id, str) and run_id in run_ids and _integrity_failed(document):
            failed = True
        for result in _integrity_targets(bundle, run_id):
            entries = result.get("evaluator_results")
            if entries is None:
                entries = []
                result["evaluator_results"] = entries
            if not isinstance(entries, list):
                raise TypeError(f"result {result.get('id')!r} evaluator_results is not a list")
            entries.append(document)
    if not failed:
        return
    for run in runs:
        if isinstance(run, dict):
            run["conclusion"] = "INCONCLUSIVE"


def _attach_advisory(bundle: dict, documents: list[dict]) -> None:
    """Store advisory results. They do not grade and they do not touch integrity.

    Each document is stored at ``assessment.advisory_results[<evaluator.id>]``,
    one document per id. Nothing is
    written when ``documents`` is empty, so a bundle with no advisory result
    has no ``advisory_results`` key.
    """
    if not documents:
        return
    assessment = bundle.get("assessment")
    if not isinstance(assessment, dict):
        assessment = {}
        bundle["assessment"] = assessment
    stored = assessment.get("advisory_results")
    if stored is None:
        stored = {}
        assessment["advisory_results"] = stored
    if not isinstance(stored, dict):
        raise TypeError("assessment advisory_results is not a mapping")
    for document in documents:
        problem = repeated_advisory_index(document)
        if problem:
            raise AdvisoryResultError(problem)
        evaluator = document.get("evaluator") if isinstance(document.get("evaluator"), dict) else {}
        name = evaluator.get("id")
        key = name if isinstance(name, str) and name else "(no evaluator id)"
        stored[key] = document
        _drop_advisory_id(bundle, "advisory_not_run", key)


def _advisory_reason(note: str | None) -> str:
    """Plain text the Reporter will accept, or ``no result`` when nothing remains.

    ``<``, ``>``, and control characters, including newlines, are replaced.
    The result is one line of at most 2000 characters.
    """
    text = "" if note is None else str(note)
    text = _BAD_REASON.sub(" ", text).strip()
    if len(text) > _REASON_LIMIT:
        text = text[:_REASON_LIMIT].rstrip()
    return text or "no result"


def _drop_advisory_id(bundle: dict, field: str, key: str) -> None:
    """Remove ``key`` from one advisory map, and the map when it is left empty."""
    assessment = bundle.get("assessment")
    if not isinstance(assessment, dict):
        return
    stored = assessment.get(field)
    if not isinstance(stored, dict) or key not in stored:
        return
    del stored[key]
    if not stored:
        del assessment[field]


def _advisory_key(evaluator: str) -> str:
    if isinstance(evaluator, str) and evaluator.strip():
        return evaluator
    return "(no evaluator id)"


def _advisory_map(bundle: dict, field: str) -> dict:
    assessment = bundle.get("assessment")
    if not isinstance(assessment, dict):
        assessment = {}
        bundle["assessment"] = assessment
    stored = assessment.get(field)
    if stored is None:
        stored = {}
        assessment[field] = stored
    if not isinstance(stored, dict):
        raise TypeError(f"assessment {field} is not a mapping")
    return stored


def _attach_advisory_provenance(bundle: dict, evaluator: str, provenance: dict) -> None:
    """Store one advisory record's provenance. It does not grade."""
    _advisory_map(bundle, "advisory_provenance")[_advisory_key(evaluator)] = provenance


def scenario_provenance_record(record: object, where: str) -> dict:
    """The checked record: exactly the seven fields, each well formed."""
    if not isinstance(record, dict):
        raise ScenarioProvenanceError(f"{where}: provenance is not an object")
    extra = sorted(set(record) - set(_SCENARIO_PROVENANCE_FIELDS))
    if extra:
        raise ScenarioProvenanceError(f"{where}: unexpected field {extra[0]!r}")
    missing = [name for name in _SCENARIO_PROVENANCE_FIELDS if name not in record]
    if missing:
        raise ScenarioProvenanceError(f"{where}: missing field {missing[0]!r}")

    def text(name: str) -> str:
        value = record[name]
        if not isinstance(value, str) or not value.strip():
            raise ScenarioProvenanceError(f"{where}: {name} is not a non-empty string")
        return value

    def classify(char: str) -> str:
        if char in "<>":
            return "markup"
        if char in _BIDI_CHARS:
            return "bidi"
        return "control"

    for name in ("line", "package_name", "installed_version"):
        value = text(name)
        bad = _BAD_PROVENANCE_TEXT.search(value)
        if bad is not None:
            kind = classify(bad.group(0))
            raise ScenarioProvenanceError(f"{where}: {name} contains a {kind} character")
        if len(value) > _PROVENANCE_TEXT_LIMIT:
            raise ScenarioProvenanceError(
                f"{where}: {name} is longer than {_PROVENANCE_TEXT_LIMIT} characters"
            )
    if _REPO.fullmatch(text("repo")) is None:
        raise ScenarioProvenanceError(f"{where}: repo {record['repo']!r} is not owner/name")
    ref = text("ref")
    if _TAG.fullmatch(ref) is None and _COMMIT.fullmatch(ref) is None:
        raise ScenarioProvenanceError(f"{where}: ref {ref!r} is not a vX.Y.Z tag or commit")
    if _COMMIT.fullmatch(text("commit")) is None:
        raise ScenarioProvenanceError(f"{where}: commit {record['commit']!r} is not 40 hex")
    if _SHA256.fullmatch(text("descriptor_sha256")) is None:
        raise ScenarioProvenanceError(f"{where}: descriptor_sha256 is not 64 lowercase hex")
    return {name: record[name] for name in _SCENARIO_PROVENANCE_FIELDS}


def _take_scenario_provenance(path: Path, document: dict, taken: dict[str, dict]) -> None:
    where = path.name
    evaluator = document.get("evaluator")
    name = evaluator.get("id") if isinstance(evaluator, dict) else None
    if not isinstance(name, str) or _EVALUATOR_ID.fullmatch(name) is None:
        raise ScenarioProvenanceError(f"{where}: evaluator id {name!r} is not valid")
    expected = name + SCENARIO_PROVENANCE_SUFFIX
    if path.name != expected:
        raise ScenarioProvenanceError(
            f"{where}: evaluator id {name!r} does not match the filename {expected!r}"
        )
    record = scenario_provenance_record(document.get("provenance"), f"{where} ({name})")
    if name in taken and taken[name] != record:
        raise ScenarioProvenanceError(
            f"{where}: two different scenario provenance records for evaluator {name}"
        )
    taken[name] = record


def _attach_scenario_provenance(bundle: dict, evaluator: str, provenance: dict) -> None:
    """Store one declared Scenario line's resolved pin. It does not grade."""
    _advisory_map(bundle, "scenario_provenance")[evaluator] = provenance


def _attach_advisory_not_run(bundle: dict, evaluator: str, outcome: str, reason: str) -> None:
    """Record a missing advisory result. Does not touch integrity or conclusions.

    The same id is removed from ``advisory_results``, so a result and a not-run
    record are never stored together.
    """
    if outcome not in {"failure", "refused"}:
        raise ValueError(f"advisory not-run outcome {outcome!r} is not failure or refused")
    key = _advisory_key(evaluator)
    _drop_advisory_id(bundle, "advisory_results", key)
    _advisory_map(bundle, "advisory_not_run")[key] = {
        "outcome": outcome,
        "reason": _advisory_reason(reason),
    }


def _attach_not_run(
    bundle: dict,
    job_result: str,
    reason: str,
    *,
    evaluator: str,
    refused: bool = False,
) -> None:
    """Record a missing integrity result for one declared evaluator.

    The loader calls this when that evaluator fails or is refused. Collecting
    result files does not.
    """
    assessment = bundle.get("assessment")
    if not isinstance(assessment, dict):
        assessment = {}
        bundle["assessment"] = assessment
    assessment["integrity_not_run"] = {
        "evaluator": evaluator,
        "job_result": job_result,
        "reason": reason,
    }
    if refused:
        assessment["integrity_not_run"]["refused"] = True
    runs = assessment.get("runs") if isinstance(assessment.get("runs"), list) else []
    for run in runs:
        if isinstance(run, dict):
            run["conclusion"] = "INCONCLUSIVE"


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 3:
        print(
            "usage: collect.py BUNDLE_MANIFEST RESULTS_DIR REPORT_DIR",
            file=sys.stderr,
        )
        return 2
    manifest = Path(args[0])
    bundle = json.loads(manifest.read_text(encoding="utf-8"))
    counts: dict = {}
    try:
        collect(
            bundle,
            Path(args[1]),
            Path(args[2]),
            counts,
        )
    except (
        ThresholdCitationError,
        DetailsCitationError,
        AdvisoryResultError,
        ScenarioProvenanceError,
    ) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    trial_appended = counts.pop("_trial_appended", 0)
    problems = counts.pop("_problems", [])
    unusable = counts.pop("_unusable", [])
    for label, where, reason in unusable:
        print(f"evaluator {label}: skipped (unusable result: {where}: {reason})")
    for line in problems:
        print(f"evaluator result not collected: {line}", file=sys.stderr)
    if problems:
        problems_path = Path(args[2]) / PROBLEMS_FILE
        problems_path.parent.mkdir(parents=True, exist_ok=True)  # reports/ may not exist yet
        problems_path.write_text("\n".join(problems) + "\n", encoding="utf-8")
    for name in sorted(counts):
        tally = counts[name]
        print(
            f"evaluator {name}: appended {tally['appended']}, "
            f"skipped {tally['skipped']} (trial not in this bundle)"
        )
    trials = sum(1 for result in bundle["results"] if isinstance(result, dict))
    if trials == 0:
        print("no trials in this bundle, so no evaluator result to append")
    elif trial_appended == 0:
        skipped = sum(
            tally.get("skipped", 0)
            for name, tally in counts.items()
            if not str(name).startswith("_") and isinstance(tally, dict)
        )
        if problems or unusable or skipped:
            pattern = (
                os.environ.get("EVALUATOR_RESULTS_PATTERN") or "(EVALUATOR_RESULTS_PATTERN unset)"
            )
            print(
                f"no evaluator result was appended to this bundle's {trials} trial(s). "
                f"Expected result documents for these trials in {args[1]}, downloaded from "
                f"artifacts matching {pattern}. Check the artifact name and prefix, and that "
                "each result's scenario.trial_id is one of this bundle's result ids.",
                file=sys.stderr,
            )
            return 1
    manifest.write_text(json.dumps(bundle, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
