# SPDX-License-Identifier: Apache-2.0
"""The lock format names no Run Integrity evaluator pin (#322).

Evaluators come only from the caller's declaration lines. A lock entry under
the old Run Integrity name is an evaluator key like any other: the lock reader
neither checks nor rejects it.
"""

import copy
from pathlib import Path

import pytest
from test_lock_format_docs_review import _minimal_v2, _read_error

ROOT = Path(__file__).parents[1]
NAME = "livingproof-evaluator-run"
# Malformed for a pin: no OWNER/NAME repository, a tag that is not vX.Y.Z, no commit.
ENTRY = {"repository": "not a repository", "tag": "latest"}


@pytest.mark.parametrize("key", [NAME, "some-other-evaluator"])
def test_an_extra_evaluator_key_gets_no_check(tmp_path, key):
    lock = _minimal_v2()
    lock.setdefault("evaluators", {})[key] = copy.deepcopy(ENTRY)
    assert _read_error(lock, tmp_path) is None


def test_the_old_run_integrity_name_is_read_like_any_other_key(tmp_path):
    named = _minimal_v2()
    named.setdefault("evaluators", {})[NAME] = copy.deepcopy(ENTRY)
    other = _minimal_v2()
    other.setdefault("evaluators", {})["some-other-evaluator"] = copy.deepcopy(ENTRY)
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    assert _read_error(named, tmp_path / "a") == _read_error(other, tmp_path / "b")


def test_no_source_or_doc_names_the_run_integrity_pin():
    found = [
        str(path.relative_to(ROOT))
        for top in ("src", "docs")
        for path in sorted((ROOT / top).rglob("*"))
        if path.is_file()
        and path.suffix != ".pyc"
        and NAME in path.read_text(encoding="utf-8", errors="replace")
    ]
    assert found == []
