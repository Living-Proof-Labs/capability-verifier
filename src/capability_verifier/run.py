# SPDX-License-Identifier: Apache-2.0
"""Run only declared evaluators against digest-verified current evidence.

This command writes evaluator results and a judgment record, not report HTML.
No declaration yields no grade. Refusals/execution errors yield no judgment file.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

from . import evaluators, judgments


def verified_trials(path: Path) -> tuple[dict, dict[str, tuple[str, str]], str]:
    if path.name != "manifest.json":
        raise evaluators.Refusal("current evidence must be supplied as its manifest.json")
    raw = path.read_bytes()
    manifest = evaluators.load_object(raw)
    if manifest.get("format") != "livingproof-hallway-evidence/2.0.0":
        raise evaluators.Refusal(
            "expected current evidence format livingproof-hallway-evidence/2.0.0"
        )
    configuration = manifest.get("configuration")
    plan = manifest.get("plan")
    if not isinstance(configuration, dict) or not isinstance(plan, dict):
        raise evaluators.Refusal("evidence configuration and plan must be objects")
    config = configuration.get("name")
    if not isinstance(config, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", config):
        raise evaluators.Refusal("evidence configuration name is missing or invalid")
    trials = manifest.get("trials")
    if not isinstance(trials, dict) or not isinstance(trials.get("results"), list):
        raise evaluators.Refusal("evidence requires trials.results")
    rows = trials["results"]
    planned_trials = plan.get("trials")
    if not isinstance(planned_trials, dict):
        raise evaluators.Refusal("evidence plan requires trials")
    count = planned_trials.get("count")
    if type(count) is not int or count < 1 or trials.get("count") != count:
        raise evaluators.Refusal("expected an exact positive planned trial count")
    found = {}
    root = path.parent.resolve()
    indexes = []
    for row in rows:
        if not isinstance(row, dict) or row.get("exception") is not None:
            raise evaluators.Refusal("trial execution failed or is malformed")
        index = row.get("index")
        if type(index) is not int or index < 1 or index in indexes:
            raise evaluators.Refusal("trial index must be a unique positive integer")
        indexes.append(index)
        relative = row.get("path")
        digest = row.get("sha256")
        if (
            not isinstance(relative, str)
            or not relative
            or Path(relative).is_absolute()
            or ".." in Path(relative).parts
        ):
            raise evaluators.Refusal("trial path must stay inside evidence")
        source = root / relative
        if not source.resolve().is_relative_to(root) or any(
            p.is_symlink() for p in [source, *source.parents] if p.is_relative_to(root)
        ):
            raise evaluators.Refusal("trial path must not traverse a symlink")
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise evaluators.Refusal("trial requires a SHA-256")
        data = source.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise evaluators.Refusal("trial evidence digest mismatch")
        evaluators.load_object(data)
        found[f"{config}-seed-{index:02d}"] = (relative, digest)
    if sorted(indexes) != list(range(1, count + 1)):
        raise evaluators.Refusal("recorded trials do not match planned trial count")
    # Reuse the producer's declared-hash validator; these are input integrity
    # checks, not reproduction or scenario verdicts.
    from .bundle_hashes import unresolved

    problems = unresolved(root)
    if problems:
        raise evaluators.Refusal("unresolved evidence hashes: " + "; ".join(problems))
    return manifest, found, hashlib.sha256(raw).hexdigest()


def run(evidence: Path, lines: str, out: Path, *, report_bundle: bool = False, **resources) -> dict:
    evidence = evidence.resolve()
    if out.exists():
        raise FileExistsError(f"output already exists: {out}")
    manifest, trials, digest = verified_trials(evidence)
    out.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=f".{out.name}-", dir=out.parent))
    try:
        records = evaluators.run_lines(
            lines, evidence=evidence, out=stage / "evaluators", work=stage / ".work", **resources
        )
        if verified_trials(evidence)[1:] != (trials, digest):
            raise evaluators.Refusal("evaluator execution changed its input evidence")
        shutil.rmtree(stage / ".work", ignore_errors=True)
        result = judgments.aggregate(trials, digest, records)
        result["input_sha256"] = digest
        result["provenance"] = [record.as_dict() for record in records]
        (stage / "judgments.json").write_text(json.dumps(result, indent=2) + "\n")
        # The released recorder selects optional video for PASS/FAIL trials from
        # this shape. Project declared verdicts only; an ungraded run selects no
        # verdict-based video, while the recorder still records every MCAP.
        statuses = {row["result_id"]: row["status"] for row in result["decisions"]}
        selection = {
            "trials": [
                {
                    "index": row["index"],
                    "status": statuses.get(
                        f"{manifest['configuration']['name']}-seed-{row['index']:02d}"
                    ),
                }
                for row in manifest["trials"]["results"]
            ]
        }
        (stage / "media-selection.json").write_text(json.dumps(selection, indent=2) + "\n")
        if report_bundle:
            write_bundle(manifest, evidence, stage, result)
        stage.rename(out)
        return result
    except BaseException:
        shutil.rmtree(stage)
        raise


def write_bundle(manifest: dict, evidence: Path, out: Path, result: dict) -> None:
    """Project already verified inputs and declared verdicts into bundle 1.1.0.

    Identity is required from the current evidence lock. No built-in catalog,
    evaluator, threshold, confidence interval, or compatibility grade is supplied.
    """
    import os

    from . import collect

    def object_field(parent, key):
        value = parent.get(key)
        if not isinstance(value, dict):
            raise evaluators.Refusal(f"report bundle requires object {key}")
        return value

    def text_field(parent, key):
        value = parent.get(key)
        if not isinstance(value, str) or not value.strip():
            raise evaluators.Refusal(f"report bundle requires nonempty {key}")
        return value

    lock = object_field(object_field(manifest, "lock"), "content")
    specs = object_field(object_field(lock, "releases"), "specs")
    robot = object_field(manifest, "robot")
    world = object_field(manifest, "world")
    config = object_field(manifest, "configuration")
    system = {
        "id": f"{text_field(robot, 'id')}/{text_field(config, 'name')}",
        "version": text_field(config, "version"),
    }
    environment = {"id": text_field(world, "id"), "version": text_field(world, "version")}
    text_field(manifest, "run_id")
    scenario = lock.get("scenario") or manifest.get("plan", {}).get("scenario")
    if not isinstance(scenario, str) or not re.fullmatch(r"[a-z0-9-]+@\d+\.\d+\.\d+", scenario):
        raise evaluators.Refusal("report bundle requires scenario identity in the input lock")
    capability, revision = scenario.split("@")
    required = {
        "repository": specs.get("repository"),
        "tag": specs.get("tag"),
        "commit": specs.get("commit"),
    }
    if (
        not all(isinstance(v, str) and v for v in required.values())
        or not re.fullmatch(r"v\d+\.\d+\.\d+", required["tag"])
        or not re.fullmatch(r"[0-9a-f]{40}", required["commit"])
    ):
        raise evaluators.Refusal(
            "report bundle requires exact specs repository, release tag and commit"
        )
    spec = {**required, "capability": capability, "revision": revision}
    commit = os.environ.get("SOURCE_COMMIT", "")
    version = os.environ.get("LIVINGPROOF_VERIFIER_VERSION", "")
    if not re.fullmatch(r"[0-9a-f]{40}", commit) or not re.fullmatch(
        r"(?:dev|\d+\.\d+\.\d+)", version
    ):
        raise evaluators.Refusal(
            "bundle producer requires SOURCE_COMMIT and LIVINGPROOF_VERIFIER_VERSION (X.Y.Z or dev)"
        )
    policy = {"id": "declared-all-required", "version": "1.0.0"}
    by_id = {item["result_id"]: item for item in result["decisions"]}
    rows = []
    directory = out / "bundle"
    (directory / "evidence").mkdir(parents=True)
    for trial in manifest["trials"]["results"]:
        ident = f"{config['name']}-seed-{trial['index']:02d}"
        relative = f"evidence/trial-{trial['index']}.json"
        shutil.copyfile(evidence.parent / trial["path"], directory / relative)
        row = {
            "id": ident,
            "spec": spec,
            "system": system,
            "environment": environment,
            "evidence": [{"id": ident, "path": relative, "sha256": trial["sha256"]}],
            "assessments": [],
            "original_result": {"index": trial["index"]},
            "provenance": {
                "run_id": manifest["run_id"],
                "lock": manifest["lock"],
                "plan": manifest["plan"],
                "input_sha256": result["input_sha256"],
            },
        }
        if version == "dev":
            row["provenance"]["producer"] = f"Unreleased build at {commit}; 0.0.0 is a placeholder"
        if ident in by_id:
            row["decision"] = {
                "status": by_id[ident]["status"],
                "policy": policy,
                "reason": "All declared grading verdicts for this trial",
                "failures": [],
                "assessor_types": [],
            }
        rows.append(row)
    run_record = {
        "capability": capability,
        "spec": spec,
        "system": system,
        "environment": environment,
        "run_id": manifest["run_id"],
        "result_ids": [r["id"] for r in rows],
        "prototype": None,
    }
    if "grade" in result:
        run_record.update(
            grade=result["grade"],
            k=None,
            n=None,
            required_passes=None,
            interval={"method": "wilson", "level": 0.95, "lower": None, "upper": None},
            failures=[],
            rationale="All declared grading evaluators must pass every trial",
        )
    assessment = {
        "format": "livingproof-run-assessment/0.1",
        "policy": policy,
        "aggregation": {"id": "declared-all-required", "version": "1.0.0"},
        "decisions": [{"result_id": r["id"], **r["decision"]} for r in rows if "decision" in r],
        "runs": [run_record],
    }
    bundle = {
        "schema_version": "1.1.0",
        "producer": {
            "id": "capability-verifier",
            "version": "0.0.0" if version == "dev" else version,
            "commit": commit,
        },
        "results": rows,
        "assessment": assessment,
    }
    # The collector validates and exports cited safe data; it never computes a grade.
    collect.collect(bundle, out / "evaluators", report_dir=out / "reports")
    (directory / "manifest.json").write_text(json.dumps(bundle, indent=2) + "\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("manifest", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument(
        "--evaluators", type=Path, help="only these declarations execute; omitted means none"
    )
    parser.add_argument("--report-bundle", action="store_true")
    parser.add_argument("--specs-root", type=Path)
    parser.add_argument("--worlds-root", type=Path)
    parser.add_argument(
        "--thresholds",
        type=lambda value: Path(value) if value else None,
        help=(
            "JSON object file for a declared line whose descriptor takes {thresholds}. "
            "Read relative to --resource-root when that is given. Empty means none. "
            "The verifier passes it through and never computes it"
        ),
    )
    parser.add_argument(
        "--resource-root",
        type=Path,
        help="the caller's checkout; --thresholds is a path inside it",
    )
    parser.add_argument("--media-dir", type=Path)
    args = parser.parse_args(argv)
    try:
        result = run(
            args.manifest,
            args.evaluators.read_text() if args.evaluators else "",
            args.out,
            report_bundle=args.report_bundle,
            specs_root=args.specs_root,
            worlds_root=args.worlds_root,
            thresholds=evaluators.caller_resource(
                args.thresholds, root=args.resource_root, name="thresholds"
            ),
            media_dir=args.media_dir,
            phase="trial",
        )
    except (evaluators.Refusal, OSError, ValueError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    print(result.get("grade", "No grading verdicts"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
