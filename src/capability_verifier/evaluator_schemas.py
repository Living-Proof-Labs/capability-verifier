# SPDX-License-Identifier: Apache-2.0
"""The evaluator contract schemas, read from the installed ``livingproof-evaluator`` package.

The package ships the schemas it was released with (``SCHEMA_ROOT``). Nothing is fetched,
so validation works offline and a contract upgrade is a bump of that dependency.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from referencing import Registry, Resource
from referencing.exceptions import Unretrievable
from referencing.jsonschema import DRAFT202012

IMPLEMENTATION_SCHEMA = "implementation.schema.json"
RESULT_SCHEMA = "evaluator-result.schema.json"
# Schemas name each other by this identifier. It is a name, not an address to download from.
SCHEMA_ID_PREFIX = "https://github.com/Living-Proof-Labs/livingproof-evaluator/schema/"


class SchemaError(Exception):
    """A contract schema the installed package does not provide, or cannot be read."""


@dataclass(frozen=True)
class ContractSchemas:
    implementation: dict
    result: dict
    registry: Registry


def _root():
    # Looked up at call time so the package that is installed now is the one that is read.
    import livingproof_evaluator_schema

    return livingproof_evaluator_schema.SCHEMA_ROOT


def _read(root, relative: str) -> bytes:
    parts = relative.split("/")
    if not relative or any(part in {"", ".", ".."} for part in parts):
        raise SchemaError(f"schema {relative!r} is not a schema path")
    node = root.joinpath(*parts)
    if not node.is_file():
        raise SchemaError(f"schema {relative} is not in the installed livingproof-evaluator")
    return node.read_bytes()


def _document(root, relative: str) -> dict:
    try:
        document = json.loads(_read(root, relative))
    except json.JSONDecodeError as exc:
        raise SchemaError(f"schema {relative} is not JSON") from exc
    if not isinstance(document, dict):
        raise SchemaError(f"schema {relative} is not an object")
    return document


def _registry(root) -> Registry:
    """Resolve schema ``$id`` values to the files of the installed package."""

    def retrieve(uri: str):
        if not uri.startswith(SCHEMA_ID_PREFIX):
            raise Unretrievable(f"no schema for {uri}")
        relative = uri[len(SCHEMA_ID_PREFIX) :]
        try:
            document = _document(root, relative)
        except SchemaError as exc:
            raise Unretrievable(relative) from exc
        return Resource.from_contents(document, default_specification=DRAFT202012)

    return Registry(retrieve=retrieve)


def load() -> ContractSchemas:
    """The implementation and result schemas, and the registry that resolves their references."""
    try:
        root = _root()
    except ImportError as exc:
        raise SchemaError(
            "the livingproof-evaluator package is not installed; it provides the contract schemas"
        ) from exc
    return ContractSchemas(
        implementation=_document(root, IMPLEMENTATION_SCHEMA),
        result=_document(root, RESULT_SCHEMA),
        registry=_registry(root),
    )
