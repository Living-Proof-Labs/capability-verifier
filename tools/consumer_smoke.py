# SPDX-License-Identifier: Apache-2.0
"""Exercise an installed verifier with a real installed synthetic declared grader.

The fixture emits requested verdicts over retained public G1 evidence. These are
orchestration examples, not new robot judgments. No simulation runs.
"""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))  # fixture transport only; never verifier source
from declared_fixture import LINE, make_repository, resources

from capability_verifier import evaluators
from capability_verifier.run import run

EVIDENCE = ROOT / "tests/fixtures/lpv-run-43402628666/unitree-g1-stock/evidence/manifest.json"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--reporter", help="installed released Reporter CLI")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="declared-smoke-") as scratch:
        exercise(args, Path(scratch))


def exercise(args, scratch):
    repo, commit = make_repository(scratch)
    results = {}
    for mode in [
        "none",
        "PASS",
        "FAIL",
        "missing",
        "refused",
        "error",
        "dependency",
        "wrong-reference",
    ]:
        output = args.out / mode.lower()
        try:
            result = run(
                EVIDENCE,
                "" if mode == "none" else LINE,
                output,
                phase="trial",
                report_bundle=True,
                **(
                    {}
                    if mode == "none"
                    else resources(
                        repo, commit, "PASS" if mode == "dependency" else mode, mode == "dependency"
                    )
                ),
            )
        except evaluators.Refusal as exc:
            if mode in {"none", "PASS", "FAIL"}:
                raise
            assert not output.exists()
            results[mode] = {"refused": str(exc), "output_exists": False}
            continue
        assert mode in {"none", "PASS", "FAIL"}
        assert result.get("grade") == (None if mode == "none" else mode)
        results[mode] = {
            "grade": result.get("grade"),
            "input_sha256": result["input_sha256"],
            "provenance": result["provenance"],
        }
        if args.reporter:
            bundle = output / "bundle/manifest.json"
            for fmt in ["json", "html"]:
                subprocess.run(
                    [
                        args.reporter,
                        "render",
                        str(bundle),
                        "--format",
                        fmt,
                        "-o",
                        str(output / ("report." + fmt)),
                    ],
                    check=True,
                )
            report = json.loads((output / "report.json").read_text())
            assert report["summaries"][0].get("grade") == (None if mode == "none" else mode)
    (args.out / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    # These are public retained-fixture/synthetic reports, not arbitrary caller
    # output. Container-owned mkdtemp roots must be readable by the host uploader.
    for path in [args.out, *args.out.rglob("*")]:
        if path.is_symlink():
            raise ValueError("unexpected symlink in smoke artifacts")
        path.chmod(0o755 if path.is_dir() else 0o644)
    print(json.dumps({mode: value.get("grade", "refused") for mode, value in results.items()}))


if __name__ == "__main__":
    main()
