# SPDX-License-Identifier: Apache-2.0
"""Declared Scenario v1.9.0, installed for real, grades the recorded runs as the
removed wrapper did (cv#292 step two; Vera's review of PR 306).

Before PR 306 a walk-corner run went to tools/run_scenario_evaluator.py with the
bundled package, and it wrote five PASS corner steps for each fixture below. The
declared loader must give the same steps now that it fills {specs_root} and
{worlds_root}. The walk-hallway trial results are the ones main wrote for the same
evidence. LIVINGPROOF_NETWORK=1: the line is resolved and installed from GitHub.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from capability_verifier.evaluators import run_lines

pytestmark = pytest.mark.skipif(
    not os.environ.get("LIVINGPROOF_NETWORK"), reason="set LIVINGPROOF_NETWORK=1"
)

ROOT = Path(__file__).parents[1]
LINE = "Living-Proof-Labs/livingproof-evaluator-scenario@v1.9.0/livingproof-evaluator.json"
CORNER_STEPS = [
    "corner-exit-reached",
    "corner-turned",
    "corner-route-limit",
    "corner-wall-contact",
    "corner-fall",
]
HALLWAY_G1_STOCK = (
    ROOT / "tests/fixtures/lpv-run-43402628666/unitree-g1-stock/evidence/manifest.json"
)


def _run(manifest: Path, tmp_path: Path) -> dict[str, list[tuple[str, str]]]:
    out = tmp_path / "out"
    records = run_lines(
        LINE + "\n",
        evidence=manifest,
        out=out,
        work=tmp_path / "work",
        phase="trial",
        kind="scenario",
        specs_root=ROOT / ".specs-hallway",
        worlds_root=ROOT / ".worlds",
    )
    assert [r.outcome for r in records] == ["result"], [r.note for r in records]
    results = {}
    for path in sorted((out / "livingproof-scenario").glob("*.json")):
        if path.name == "thresholds.json":
            continue
        document = json.loads(path.read_text(encoding="utf-8"))
        assert document["evaluator"]["version"] == "1.9.0"
        results[path.name] = [(s["id"], s["verdict"]) for s in document["scenario"]["steps"]]
    return results


@pytest.mark.parametrize("robot", ["g1-stock", "t1-stock", "go1-playground"])
def test_declared_walk_corner_matches_the_removed_wrapper(robot, tmp_path):
    results = _run(ROOT / "tests/fixtures/corner" / robot / "manifest.json", tmp_path)
    assert len(results) == 1
    (steps,) = results.values()
    assert steps == [(step, "PASS") for step in CORNER_STEPS]


def test_declared_walk_hallway_matches_main(tmp_path):
    results = _run(HALLWAY_G1_STOCK, tmp_path)
    expected = [
        ("hallway-exit-reached", "PASS"),
        ("hallway-lateral-limit", "FAIL"),
        ("hallway-wall-contact", "FAIL"),
        ("hallway-fall", "PASS"),
    ]
    assert results == {f"stock-seed-0{n}.json": expected for n in (1, 2, 3)}
