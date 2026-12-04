# SPDX-License-Identifier: Apache-2.0
"""Prove the verifier an environment imports is the installed release archive.

Run with ``python -I`` from the environment under test. The copy must sit inside that
environment and name the expected release, so neither a bundled copy in a shared image
nor the checkout's source tree can satisfy the check.
"""

import sys
from pathlib import Path


def require_inside(module_file: str, prefix: str) -> Path:
    """Return the module path, or refuse one that is not inside the environment prefix."""
    module = Path(module_file).resolve()
    root = Path(prefix).resolve()
    if not module.is_relative_to(root):
        raise SystemExit(f"{module} is not inside the environment {root}")
    return module


def main(version: str) -> None:
    from importlib.metadata import distribution, packages_distributions

    import capability_verifier

    dist = distribution("livingproof-verifier")
    if dist.version != version:
        raise SystemExit(f"installed {dist.version}, expected {version}")
    assert packages_distributions()["capability_verifier"] == [dist.metadata["Name"]]
    (entry,) = dist.entry_points.select(group="livingproof.capability.commands", name="verify")
    assert entry.value == "capability_verifier.plugin:verify"
    module = require_inside(capability_verifier.__file__, sys.prefix)
    print(f"installed livingproof-verifier {dist.version} from {module}")


if __name__ == "__main__":
    main(sys.argv[1])
