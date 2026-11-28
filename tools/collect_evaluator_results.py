# SPDX-License-Identifier: Apache-2.0
"""Append evaluator result documents onto a bundle manifest.

Runs ``capability_verifier.collect`` from a checkout. The report job in
``scenario.yml`` runs ``src/capability_verifier/collect.py`` directly from the
workflow-source checkout; this wrapper is for the same command from a repository
checkout with the package importable.
"""

from capability_verifier.collect import main

if __name__ == "__main__":
    raise SystemExit(main())
