# SPDX-License-Identifier: Apache-2.0
"""Renovate bumps livingproof-sim-mujoco and livingproof-common together (#382).

The two pins lock each other: a sim-mujoco bump needs the Common it pins, and a
Common-only bump conflicts with the current sim-mujoco pin. This reads the
repository's package rules the way Renovate applies them (later values win) and
checks that both packages share one group with the internal schedule and limits.

Those settings live on the group itself so the coupled pull request is not
rate-limited before collaboration-guidelines#204 teaches the shared preset to
treat Living Proof PyPI packages as internal by name. After #204 the values stay
the same, so the rule works with or without that preset change.
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COUPLED = ("livingproof-sim-mujoco", "livingproof-common")
# What the shared preset's last rule gives Living Proof releases.
INTERNAL = {"schedule": ["at any time"], "prHourlyLimit": 0, "prConcurrentLimit": 0}
SETTINGS = ("groupName", *INTERNAL)


def _rules():
    return json.loads((ROOT / "renovate.json").read_text(encoding="utf-8"))["packageRules"]


def _name_matches(patterns, name):
    for pattern in patterns:
        if pattern.startswith("/") and pattern.endswith("/"):
            if re.search(pattern[1:-1], name):
                return True
        elif pattern == name:
            return True
    return False


def _applies(rule, manager, datasource, name, filename):
    if "matchManagers" in rule and manager not in rule["matchManagers"]:
        return False
    if "matchDatasources" in rule and datasource not in rule["matchDatasources"]:
        return False
    if "matchFileNames" in rule and filename not in rule["matchFileNames"]:
        return False
    if "matchPackageNames" in rule and not _name_matches(rule["matchPackageNames"], name):
        return False
    if "matchDepNames" in rule and not _name_matches(rule["matchDepNames"], name):
        return False
    return "matchPackageNames" in rule or "matchDepNames" in rule


def _settings(name, manager="pep621", datasource="pypi", filename="pyproject.toml"):
    effective = {}
    for rule in _rules():
        if _applies(rule, manager, datasource, name, filename):
            effective.update({key: rule[key] for key in SETTINGS if key in rule})
    return effective


def _group_name():
    names = {_settings(name)["groupName"] for name in COUPLED}
    assert len(names) == 1
    group = names.pop()
    assert group
    return group


def test_sim_mujoco_and_common_share_one_group():
    assert _settings("livingproof-sim-mujoco")["groupName"] == _group_name()
    assert _settings("livingproof-common")["groupName"] == _group_name()


def test_coupled_group_uses_internal_schedule_and_limits():
    for name in COUPLED:
        got = _settings(name)
        for key, value in INTERNAL.items():
            assert got[key] == value, name


def test_unrelated_packages_are_not_in_the_coupled_group():
    group = _group_name()
    for name in ("pyyaml", "jsonschema", "livingproof-capability-report", "numpy", "pytest"):
        assert _settings(name).get("groupName") != group, name


def test_repin_git_fixture_is_not_in_the_coupled_group():
    # The fixture rule matches the git source's rewritten packageName; this group
    # is pep621/pypi only, so it must not pull that pin into the coupled PR.
    fixture = _settings(
        "Living-Proof-Labs/livingproof-sim-mujoco",
        datasource="git-tags",
        filename="tests/fixtures/repin/pyproject.toml",
    )
    assert "groupName" not in fixture


def test_coupled_group_does_not_override_automerge():
    # The shared preset automerges internal releases; the group must not change that.
    group = _group_name()
    found = [rule for rule in _rules() if rule.get("groupName") == group]
    assert len(found) == 1
    assert "automerge" not in found[0]
    assert "platformAutomerge" not in found[0]
    assert found[0]["matchManagers"] == ["pep621"]
    assert found[0]["matchDatasources"] == ["pypi"]
    assert set(found[0]["matchPackageNames"]) == set(COUPLED)
