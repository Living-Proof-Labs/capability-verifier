# SPDX-License-Identifier: Apache-2.0
"""Verify an explicitly declared release pin, not a bundled evaluator dependency."""

import os
import re
import subprocess

import pytest

from capability_verifier.evaluators import parse_lines, resolve_ref

LINE = "Living-Proof-Labs/livingproof-evaluator-run@v1.9.0/livingproof-evaluator.json"

pytestmark = pytest.mark.skipif(
    os.environ.get("LIVINGPROOF_NETWORK") != "1",
    reason="set LIVINGPROOF_NETWORK=1 to resolve the declared evaluator tag",
)


def test_the_declared_tag_resolves_to_the_remote_commit():
    declaration = parse_lines(LINE)[0]
    assert re.fullmatch(r"v\d+\.\d+\.\d+", declaration.ref)
    remote = subprocess.run(
        [
            "git",
            "ls-remote",
            f"https://github.com/{declaration.repository}.git",
            f"refs/tags/{declaration.ref}",
            f"refs/tags/{declaration.ref}^{{}}",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    refs = dict(line.split()[::-1] for line in remote.stdout.splitlines())
    tag = f"refs/tags/{declaration.ref}"
    expected = refs.get(tag + "^{}", refs.get(tag))
    assert expected and re.fullmatch(r"[0-9a-f]{40}", expected)
    assert resolve_ref(declaration) == expected
