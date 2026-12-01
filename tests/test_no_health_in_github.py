# SPDX-License-Identifier: Apache-2.0
"""CI must not select any named production evaluator implicitly."""

from pathlib import Path

ROOT = Path(__file__).parents[1]


def test_no_named_production_evaluator_pin_under_github():
    forbidden = (
        "livingproof-evaluator-health",
        "livingproof-evaluator-scenario",
        "livingproof-evaluator-run",
    )
    hits = []
    for path in sorted((ROOT / ".github").rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        for n, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
            if any(value in line for value in forbidden):
                hits.append(f"{path.relative_to(ROOT)}:{n}: {line}")
    assert not hits, "\n".join(hits)
