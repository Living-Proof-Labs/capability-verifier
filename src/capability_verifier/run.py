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


def verified_trials(path: Path) -> tuple[dict, dict[str, str], str]:
    raw = path.read_bytes()
    manifest = evaluators.load_object(raw)
    if manifest.get("format") != "livingproof-hallway-evidence/2.0.0":
        raise evaluators.Refusal(
            "expected current evidence format livingproof-hallway-evidence/2.0.0"
        )
    config = manifest.get("configuration", {}).get("name")
    if not isinstance(config, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", config):
        raise evaluators.Refusal("evidence configuration name is missing or invalid")
    trials = manifest.get("trials")
    if not isinstance(trials, dict) or not isinstance(trials.get("results"), list):
        raise evaluators.Refusal("evidence requires trials.results")
    rows = trials["results"]
    count = manifest.get("plan", {}).get("trials", {}).get("count")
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
        found[f"{config}-seed-{index:02d}"] = digest
    if sorted(indexes) != list(range(1, count + 1)):
        raise evaluators.Refusal("recorded trials do not match planned trial count")
    return manifest, found, hashlib.sha256(raw).hexdigest()


def run(evidence: Path, lines: str, out: Path, **resources) -> dict:
    evidence = evidence.resolve()
    if out.exists():
        raise FileExistsError(f"output already exists: {out}")
    _, trials, digest = verified_trials(evidence)
    out.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=f".{out.name}-", dir=out.parent))
    try:
        records = evaluators.run_lines(
            lines, evidence=evidence, out=stage / "evaluators", **resources
        )
        result = judgments.aggregate(trials, digest, records)
        result["input_sha256"] = digest
        result["provenance"] = [record.as_dict() for record in records]
        (stage / "judgments.json").write_text(json.dumps(result, indent=2) + "\n")
        stage.rename(out)
        return result
    except BaseException:
        shutil.rmtree(stage)
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("manifest", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument(
        "--evaluators", type=Path, help="only these declarations execute; omitted means none"
    )
    parser.add_argument("--specs-root", type=Path)
    parser.add_argument("--worlds-root", type=Path)
    parser.add_argument(
        "--thresholds", type=Path, help="explicit resource required by some released descriptors"
    )
    parser.add_argument("--media-dir", type=Path)
    args = parser.parse_args(argv)
    try:
        result = run(
            args.manifest,
            args.evaluators.read_text() if args.evaluators else "",
            args.out,
            specs_root=args.specs_root,
            worlds_root=args.worlds_root,
            thresholds=args.thresholds,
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
