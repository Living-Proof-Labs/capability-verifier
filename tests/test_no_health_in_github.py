# SPDX-License-Identifier: Apache-2.0
"""The verifier's own CI never declares or names Health (#323).

Health was removed from the Action (verification-reports-action#116). It comes back
only once the evaluator contract lets it declare its own content, so the end-to-end
check declares no Health line and no file under ``.github/`` names it.
"""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).parents[1]
GITHUB = ROOT / ".github"
E2E = GITHUB / "scenario-e2e"
CHECKER = GITHUB / "scripts/check_scenario_e2e.py"


def _declared_lines(monkeypatch) -> list[str]:
    spec = importlib.util.spec_from_file_location("check_scenario_e2e", CHECKER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.chdir(ROOT)
    body = module.plan(E2E, ROOT).split("evaluators<<", 1)[1].splitlines()
    return body[1:-1]


def test_scenario_e2e_declares_no_health_line(monkeypatch):
    lines = _declared_lines(monkeypatch)
    assert lines, "the e2e plan declares no evaluator lines"
    assert not [line for line in lines if "livingproof-evaluator-health" in line], lines


def test_no_file_under_github_names_health():
    hits = []
    for path in sorted(GITHUB.rglob("*")):
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), 1):
            if "health" in line.lower():
                hits.append(f"{path.relative_to(ROOT).as_posix()}:{number}: {line.strip()}")
    assert not hits, "\n".join(hits)
