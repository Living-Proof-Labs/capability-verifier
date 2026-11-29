# SPDX-License-Identifier: Apache-2.0
"""Catalog roots must be filled, not left as literal {specs_root} (cv#292, Vera on v4.2.1)."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from test_evaluators import (
    COMMIT,
    ROOT,
    SCENARIO_WITH_ROOTS,
    _no_branch,
    _plant,
    _resolve,
    _scenario_with_roots,
    _schema_fetch,
)
from test_scenario_loader import HALLWAY, _manifest

from capability_verifier.evaluators import (
    _TOKEN,
    _expand,
    _fill,
    _scenario_values,
    route_lines,
    run_lines,
)

SPECS = "/catalog/specs"
WORLDS = "/catalog/worlds"
LINE = "acme/widgets@v1.2.3/scenario.json"


def _values() -> dict[str, str | None]:
    values = _scenario_values(Path("/e/manifest.json"), Path("/e/out"))
    values.update(specs_root=SPECS, worlds_root=WORLDS, thresholds="/e/thresholds.json")
    return values


def test_token_pattern_names_the_catalog_roots():
    """_TOKEN must match {specs_root} and {worlds_root} or _fill leaves them literal."""
    assert _TOKEN.search("{specs_root}")
    assert _TOKEN.search("{worlds_root}")
    assert _TOKEN.search("{evidence_manifest}")


def test_a_catalog_root_placeholder_is_filled_when_its_value_is_given():
    """v4.2.1 left the literal {specs_root} in the command; Vera reproduced it."""
    values = _values()
    assert _fill("{specs_root}", values) == SPECS
    assert _fill("{worlds_root}", values) == WORLDS
    command = _expand(_scenario_with_roots()["arguments"], values)
    assert "{specs_root}" not in command
    assert "{worlds_root}" not in command
    assert command == [
        "/e/manifest.json",
        "--thresholds",
        "/e/thresholds.json",
        "--out",
        "/e/out",
        "--specs-root",
        SPECS,
        "--worlds-root",
        WORLDS,
    ]
    media = _expand(
        _scenario_with_roots()["media"]["arguments"],
        {**values, "media_dir": "/e/media", "identity": "git+https://example"},
    )
    assert media == [
        "/e/manifest.json",
        "/e/media",
        "/e/out",
        "--specs-root",
        SPECS,
        "--worlds-root",
        WORLDS,
        "--identity",
        "git+https://example",
    ]


def test_scenario_values_carry_the_catalog_roots():
    values = _scenario_values(
        Path("/e/manifest.json"),
        Path("/e/out"),
        specs_root=SPECS,
        worlds_root=WORLDS,
        thresholds="/e/thresholds.json",
    )
    assert values["specs_root"] == SPECS
    assert values["worlds_root"] == WORLDS


def test_run_lines_passes_catalog_roots_into_the_declared_command(tmp_path, monkeypatch):
    """The roots declared.assess already has must reach the evaluator argv."""
    import capability_verifier.evaluators as ev

    monkeypatch.setattr(ev, "_hallway_thresholds", lambda manifest: {"time_limit": 27.0})
    evidence = _manifest(tmp_path / "manifest.json", HALLWAY)
    calls: list = []

    def run(command, **kwargs):
        calls.append(list(command))
        if command[:2] == ["git", "ls-remote"]:
            return _no_branch(command, **kwargs)
        if command[0] == "uv" and command[1] == "pip":
            _plant(Path(command[4]), "livingproof-evaluator-scenario", "1.9.0", COMMIT)
        return subprocess.CompletedProcess(command, 0, "", "")

    run_lines(
        LINE + "\n",
        evidence=evidence,
        out=tmp_path / "out",
        work=tmp_path / "work",
        phase="trial",
        kind="scenario",
        specs_root=tmp_path / "specs",
        worlds_root=tmp_path / "worlds",
        fetch=lambda url: _schema_fetch(url),
        resolve=_resolve,
        run=run,
        injected={LINE: SCENARIO_WITH_ROOTS.read_bytes()},
    )
    command = next(item for item in calls if "-m" in item)
    assert str(tmp_path / "specs") in command
    assert str(tmp_path / "worlds") in command
    assert "{specs_root}" not in command
    assert "{worlds_root}" not in command
    assert command[command.index("--specs-root") + 1] == str(tmp_path / "specs")
    assert command[command.index("--worlds-root") + 1] == str(tmp_path / "worlds")


def test_a_world_graded_declaration_routes_to_declared(tmp_path):
    corner = _manifest(
        tmp_path / "corner.json",
        {"lock": {"content": {"scenario": "walk-corner@0.1.0"}}},
    )
    common = {
        "fetch": lambda url: _schema_fetch(url),
        "resolve": _resolve,
        "run": _no_branch,
        "injected": {LINE: SCENARIO_WITH_ROOTS.read_bytes()},
    }
    assert route_lines(LINE + "\n", corner, **common) == "declared"


def test_run_scenario_wrappers_are_gone():
    assert not (ROOT / "tools" / "run_scenario_evaluator.py").is_file()
    assert not (ROOT / "tools" / "run_scenario_media.py").is_file()


def test_hallway_module_is_gone():
    assert not (ROOT / "src" / "capability_verifier" / "hallway.py").is_file()


def test_pyproject_does_not_bundle_the_scenario_evaluator():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(
        r"^dependencies\s*=\s*\[.*?\]",
        text,
        re.MULTILINE | re.DOTALL,
    )
    runtime = re.search(r"^dependencies\s*=\s*\[(.*?)\]", text, re.MULTILINE | re.DOTALL)
    assert runtime is not None
    assert "livingproof-evaluator-scenario" not in runtime.group(1)


def test_the_lock_format_does_not_require_the_scenario_pin():
    definition = (ROOT / "src" / "capability_verifier" / "definition.py").read_text(
        encoding="utf-8"
    )
    assert '"evaluators": ("livingproof-evaluator-scenario",)' not in definition
