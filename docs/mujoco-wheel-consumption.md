<!-- SPDX-License-Identifier: Apache-2.0 -->

# Check a MuJoCo wheel before adopting it

The current Verifier lock selects MuJoCo v3.2.5 from Git. That runner's build
and runtime both require the Common 1.0.0 GitHub wheel; the runtime also
requires Scenario Parameters from Git. Updating only the Verifier's development
Reporter to 5.0.5 cannot resolve that lock, since Reporter requires Common
1.0.51 or newer. Do not change the Common override or guess the next MuJoCo
version to work around the conflict.

Start with the first immutable MuJoCo release whose original wheel and source
archive are published on PyPI without direct URL dependencies. Match both
files to the immutable GitHub release, the release checksums, and the PyPI
provenance. Keep the wheel's verified SHA-256. In a fresh Python 3.12 virtual
environment, install that wheel with its `media` extra, the Verifier's
non-simulator runtime dependencies, and `packaging` for the metadata check.
Use a separately verified local wheelhouse and
`uv pip install --offline --no-index --find-links <wheelhouse> ...`, followed
by `uv pip check --offline --python /path/to/candidate-venv/bin/python`.
Do not install over the existing locked Verifier environment.

Then use that environment's Python from this checkout:

```sh
/path/to/candidate-venv/bin/python -I tools/check_mujoco_candidate.py \
  /path/to/original/livingproof_sim_mujoco-VERSION-py3-none-any.whl \
  --sha256 VERIFIED_SHA256
```

The command checks the supplied wheel hash, rejects direct URL requirements,
and checks that the exercised installed modules match the original wheel.
It then uses existing retained evidence to check Verifier hashes and media
selection, and exercises a cached model pin with downloads refused. Run with
the network disabled on a native host. It does not run a simulation, record
media, grade a robot, or change any lock. A successful preflight still needs
a separately reviewed dependency and lock update, then the ordinary native
simulation and media checks.
