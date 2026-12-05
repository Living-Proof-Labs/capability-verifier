"""Synthetic contract fixture: selected verdicts test orchestration, not a robot."""

import argparse
import hashlib
import json
from pathlib import Path


def main():
    p = argparse.ArgumentParser()
    p.add_argument("manifest", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument(
        "--mode",
        choices=["PASS", "FAIL", "missing", "refused", "error", "wrong-reference"],
        default="PASS",
    )
    p.add_argument("--thresholds", type=Path)
    a = p.parse_args()
    if a.thresholds is not None:
        # A resource the caller passed through: the verdict is what the file says, so a
        # test sees whether the file itself reached this process.
        a.mode = json.loads(a.thresholds.read_text())["verdict"]
    if a.mode == "refused":
        return 2
    if a.mode == "error":
        return 3
    if a.mode == "missing":
        return 0
    raw = a.manifest.read_bytes()
    manifest = json.loads(raw)
    a.out.mkdir(parents=True, exist_ok=True)
    for trial in manifest["trials"]["results"]:
        observation = (a.manifest.parent / trial["path"]).read_bytes()
        ident = f"{manifest['configuration']['name']}-seed-{trial['index']:02d}"
        document = {
            "format": "livingproof-evaluator-result/1.1.0",
            "evaluator": {
                "id": "declared-fixture",
                "kind": "scenario",
                "version": "1.0.0",
                "execution": "deterministic",
                "display_name": "Declared fixture",
                "publisher": "Test fixture",
                "icon": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M2 2h20v20H2z"/></svg>',
            },
            "inputs": [
                {
                    "role": "manifest",
                    "uri": a.manifest.name,
                    "sha256": hashlib.sha256(raw).hexdigest(),
                },
                {
                    "role": "observation",
                    "uri": ("./" if a.mode == "wrong-reference" else "") + trial["path"],
                    "sha256": hashlib.sha256(observation).hexdigest(),
                },
            ],
            "timestamps": {
                "started_at": "2026-11-30T00:00:00Z",
                "completed_at": "2026-11-30T00:00:00Z",
            },
            "scenario": {
                "trial_id": ident,
                "steps": [
                    {
                        "id": "fixture-verdict",
                        "verdict": "PASS" if a.mode == "wrong-reference" else a.mode,
                        "summary": "Synthetic orchestration fixture; not a robot assessment",
                    }
                ],
            },
        }
        (a.out / f"{ident}.json").write_text(json.dumps(document) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
