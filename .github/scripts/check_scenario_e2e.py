#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare scenario.yml end-to-end artifacts with .github/scenario-e2e/expected.json (#307).

The Verify job ``scenario-e2e`` calls this commit's scenario.yml once per case, with
artifact prefix ``scenario-e2e-<case>-``. This script fails unless that job succeeded
and every expected artifact holds exactly the expected card:

* an evaluator result file (``livingproof-evaluator-result/*``) is its step ids and
  verdicts, in order;
* a ``.txt`` note is its text;
* any other file is ``"file"`` (present, content not compared);
* an artifact given as ``"present"`` must exist and hold at least one file;
* a downloaded artifact that expected.json does not list is a problem, so a Scenario
  job that starts writing results (or stops) changes expected.json in the same change.

A file that is expected and missing, or present and not expected, is a problem too, so a
run that grades an unsupported robot, or stops grading a supported one, fails. Stdlib only.

    check_scenario_e2e.py --expected .github/scenario-e2e/expected.json \
        --artifacts artifacts --result "$SCENARIO_E2E_RESULT"

``--plan DIR`` prints the GITHUB_OUTPUT lines ``cases`` (DIR/cases.json's cases, one
line of JSON) and ``evaluators`` (DIR/evaluators.txt) for the scenario-e2e matrix, after
checking that every case names a caller lock that exists and that the lines declare
livingproof-evaluator-scenario.

    check_scenario_e2e.py --plan .github/scenario-e2e >> "$GITHUB_OUTPUT"
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PREFIX = "scenario-e2e-"
FORMAT = "capability-verifier-scenario-e2e/0.1"
SCENARIO_REPOSITORY = "Living-Proof-Labs/livingproof-evaluator-scenario"
DELIMITER = "SCENARIO_E2E_EVALUATORS"


def card(path: Path):
    """What a file in an artifact contributes to the card."""
    if path.suffix == ".txt":
        return path.read_text(encoding="utf-8").strip()
    if path.suffix == ".json":
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            return "file"
        if isinstance(document, dict) and str(document.get("format", "")).startswith(
            "livingproof-evaluator-result/"
        ):
            steps = (document.get("scenario") or {}).get("steps") or []
            return {str(step.get("id")): str(step.get("verdict")) for step in steps}
    return "file"


def observed(directory: Path) -> dict:
    return {
        path.relative_to(directory).as_posix(): card(path)
        for path in sorted(directory.rglob("*"))
        if path.is_file()
    }


def problems(expected: dict, artifacts: Path, result: str) -> list[str]:
    found: list[str] = []
    if result != "success":
        found.append(f"scenario-e2e job result is {result!r}, not 'success'")
    if expected.get("format") != FORMAT:
        found.append(f"expected file format is {expected.get('format')!r}, not {FORMAT!r}")
    cases = expected.get("cases") or {}
    for directory in sorted(artifacts.glob(PREFIX + "*")):
        owners = [c for c in cases if directory.name.startswith(f"{PREFIX}{c}-")]
        if not owners:
            found.append(f"artifact {directory.name} belongs to no expected case")
            continue
        case = max(owners, key=len)
        artifact = directory.name.removeprefix(f"{PREFIX}{case}-")
        if artifact not in cases[case]:
            found.append(f"{case}: artifact {directory.name} is unexpected")
    for case, wanted in sorted(cases.items()):
        for artifact, files in sorted(wanted.items()):
            name = f"{PREFIX}{case}-{artifact}"
            directory = artifacts / name
            if not directory.is_dir():
                found.append(f"{case}: artifact {name} is missing")
                continue
            seen = observed(directory)
            if files == "present":
                if not seen:
                    found.append(f"{case}: artifact {name} is empty")
                continue
            for path in sorted(set(files) | set(seen)):
                if path not in seen:
                    found.append(f"{case}: {artifact}/{path} is missing (expected {files[path]!r})")
                elif path not in files:
                    found.append(f"{case}: {artifact}/{path} is unexpected (found {seen[path]!r})")
                elif seen[path] != files[path]:
                    found.append(
                        f"{case}: {artifact}/{path} is {seen[path]!r}, expected {files[path]!r}"
                    )
    return found


def plan(directory: Path, root: Path | None = None) -> str:
    """GITHUB_OUTPUT text for the scenario-e2e matrix and its declaration lines."""
    root = Path.cwd() if root is None else root
    cases = json.loads((directory / "cases.json").read_text(encoding="utf-8"))["cases"]
    if not cases:
        raise SystemExit("cases.json has no cases")
    for case in cases:
        lock = root / case["verification_lock"]
        if not lock.is_file():
            raise SystemExit(f"{case['id']}: caller lock {case['verification_lock']} is missing")
        if case["artifact_prefix"] != f"{PREFIX}{case['id']}-":
            raise SystemExit(f"{case['id']}: artifact_prefix must be {PREFIX}{case['id']}-")
    lines = (directory / "evaluators.txt").read_text(encoding="utf-8")
    declared = [
        line.strip()
        for line in lines.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    if not any(line.startswith(SCENARIO_REPOSITORY + "@") for line in declared):
        raise SystemExit("evaluators.txt declares no livingproof-evaluator-scenario line")
    body = "\n".join(declared)
    return (
        f"cases={json.dumps(cases, separators=(',', ':'))}\n"
        f"evaluators<<{DELIMITER}\n{body}\n{DELIMITER}\n"
    )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--plan", type=Path, help="print the scenario-e2e matrix outputs")
    parser.add_argument("--expected", type=Path)
    parser.add_argument("--artifacts", type=Path)
    parser.add_argument("--result", help="needs.scenario-e2e.result")
    args = parser.parse_args(argv)
    if args.plan is not None:
        sys.stdout.write(plan(args.plan))
        return 0
    if args.expected is None or args.artifacts is None or args.result is None:
        parser.error("--expected, --artifacts and --result are required without --plan")
    expected = json.loads(args.expected.read_text(encoding="utf-8"))
    found = problems(expected, args.artifacts, args.result)
    observed_cards = {
        directory.name: observed(directory)
        for directory in sorted(args.artifacts.glob(PREFIX + "*"))
        if directory.is_dir()
    }
    print("Observed cards:")
    print(json.dumps(observed_cards, indent=2))
    if found:
        for problem in found:
            print(f"::error::{problem}")
        return 1
    print(f"scenario.yml end to end: {len(expected['cases'])} cases match expected.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
