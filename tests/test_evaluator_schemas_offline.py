# SPDX-License-Identifier: Apache-2.0
"""The contract schemas come from the installed livingproof-evaluator package (#385).

Validation of descriptors and results needs no network and no contract tag. Each test
blocks every outbound connection and the loader's own fetch, so a change that goes back
to downloading the schemas from GitHub fails here.
"""

from __future__ import annotations

import json
import shutil
import socket
import urllib.request

import pytest
from test_evaluators import COMMIT, LINE, _no_branch, _result

from capability_verifier import evaluators
from capability_verifier.evaluators import Refusal, prepare

DESCRIPTOR = {
    "format": "livingproof-evaluator-implementation/1",
    "id": "example-integrity",
    "kind": "integrity",
    "grading": "none",
    "package": {"name": "example-integrity"},
    "runtime": {"python": "3.12"},
    "entrypoint": {"module": "example_integrity"},
    "arguments": ["{evidence_manifest}", "--out", "{result}"],
    "exit_codes": {"0": "result", "2": "refused"},
    "result": "livingproof-evaluator-result/1.2.0",
}


def _resolve(repository, tag):
    assert repository == "acme/widgets", f"{repository} was resolved; only the declared line may be"
    return COMMIT


@pytest.fixture
def offline(monkeypatch):
    """Refuse every network path, and report what the loader tried to fetch."""
    attempts: list[str] = []

    def blocked(*args, **kwargs):
        attempts.append(repr(args[:1]))
        raise AssertionError("network access is blocked")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(urllib.request, "urlopen", blocked)
    monkeypatch.setattr(evaluators, "fetch_bytes", blocked)
    return attempts


def _prepare(document: dict, **kwargs):
    body = json.dumps(document).encode()
    return prepare(LINE + "\n", resolve=_resolve, run=_no_branch, injected={LINE: body}, **kwargs)


def test_a_descriptor_validates_with_no_network(offline):
    prepared = _prepare(DESCRIPTOR)
    assert [item.document["id"] for item in prepared] == ["example-integrity"]
    assert offline == []


def test_a_descriptor_the_installed_schema_rejects_is_refused_offline(offline):
    with pytest.raises(Refusal, match="implementation schema"):
        _prepare({**DESCRIPTOR, "surprise": True})
    with pytest.raises(Refusal, match="implementation schema"):
        _prepare({k: v for k, v in DESCRIPTOR.items() if k != "entrypoint"})


def test_a_result_is_checked_against_the_installed_schema_offline(offline):
    prepared = _prepare(DESCRIPTOR)[0]
    good = _result("livingproof-evaluator-result/1.2.0")
    evaluators._accept_result(good, DESCRIPTOR, prepared.result_schema, prepared.registry)
    bad = {k: v for k, v in good.items() if k != "inputs"}
    with pytest.raises(Refusal, match="evaluator-result schema"):
        evaluators._accept_result(bad, DESCRIPTOR, prepared.result_schema, prepared.registry)


def test_references_between_schema_files_resolve_offline(offline):
    # The implementation schema refers to defs.schema.json by relative and absolute id.
    document = {**DESCRIPTOR, "id": "Not A Slug"}
    with pytest.raises(Refusal, match="implementation schema"):
        _prepare(document)


def test_only_the_declared_descriptor_is_fetched(monkeypatch):
    urls: list[str] = []

    def fetch(url: str) -> bytes:
        urls.append(url)
        return json.dumps(DESCRIPTOR).encode()

    prepare(LINE + "\n", fetch=fetch, resolve=_resolve, run=_no_branch)
    assert urls == [f"https://raw.githubusercontent.com/acme/widgets/{COMMIT}/widget.json"]


def test_the_loader_uses_the_schemas_of_the_installed_package(offline, monkeypatch, tmp_path):
    """Changing the installed contract changes what the verifier accepts."""
    import livingproof_evaluator_schema as package

    root = tmp_path / "schema"
    shutil.copytree(package.SCHEMA_ROOT, root)
    path = root / "implementation.schema.json"
    schema = json.loads(path.read_text())
    schema["properties"]["id"] = {"const": "only-this-id"}
    path.write_text(json.dumps(schema))
    monkeypatch.setattr(package, "SCHEMA_ROOT", root)
    with pytest.raises(Refusal, match="implementation schema"):
        _prepare(DESCRIPTOR)
    assert _prepare({**DESCRIPTOR, "id": "only-this-id"})


def test_no_git_command_reaches_a_contract_tag(offline, monkeypatch):
    seen: list[list[str]] = []

    def run(command, **kwargs):
        seen.append(list(command))
        return _no_branch(command, **kwargs)

    body = json.dumps(DESCRIPTOR).encode()
    prepare(LINE + "\n", resolve=_resolve, run=run, injected={LINE: body})
    assert all("livingproof-evaluator" not in " ".join(command) for command in seen)
