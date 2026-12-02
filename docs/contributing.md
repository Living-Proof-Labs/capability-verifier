# Contribute and get help

Use the [issue tracker](https://github.com/Living-Proof-Labs/capability-verifier/issues)
for reproducible bugs, questions and proposed changes. Include the source revision,
command, expected result and observed result. This is the existing project help
route, not a support-service guarantee.

Read the explicitly adopted
[collaboration-guidelines v6.0.0](https://github.com/Living-Proof-Labs/collaboration-guidelines/blob/v6.0.0/AGENTS.md)
and this repository's [local additions](../AGENTS.md). The released
[documentation recipe](https://github.com/Living-Proof-Labs/collaboration-guidelines/blob/v6.0.0/docs/documentation-recipe.md)
organizes this manual; shared guidance is linked rather than copied. Current manual
and directory links are navigation exceptions, not moving dependency pins.

Use `task setup`, `task check`, `task test` and `task verify` from the host. Inside
the prepared runtime use `task -t Taskfile.runtime.yml` with the same task name.
[Generated Task reference](../tasks.md) records actual commands and execution contexts.
Open a focused pull request with verification evidence, and follow the released
[independent review procedure](https://github.com/Living-Proof-Labs/collaboration-guidelines/blob/v6.0.0/docs/independent-review.md).

Keep evidence collection, assessment and grading policy separate. Preserve negative
and insufficient evidence, provenance, exact fixture/spec/executor pins and the
existing runtime behavior. Passing expectation tests is not robot certification.
See [verification and preview reproduction](documentation.md) and
[license scopes](license.md).

## Pins Renovate does not update on its own

`renovate.json` disables two pins with `enabled: false`. Each rule names both the
file path and the package name, so the same package in another file, and other
packages in these files, still receive updates. The shared organization preset
is unchanged.

`livingproof-sim-mujoco` in `tests/fixtures/repin/pyproject.toml` is a test
fixture coupled to `tests/fixtures/repin/verification.lock.json`. It is not a
runtime dependency. Updating the tag alone fails the repin tests. Renovate
resolves that git source to package name `Living-Proof-Labs/livingproof-sim-mujoco`
and keeps the dependency name `livingproof-sim-mujoco`, so the rule matches
both, with the fixture file.

`ghcr.io/living-proof-labs/livingproof-capability-report` at 1.6.0 in
`.github/workflows/verify.yml` is the legacy demonstration image.
`tools/check_demo.py` requires reporter 1.6.0. Workflows do not reference that
image at another version: the hallway workflow builds its reporter image from a
verification lock. The rule therefore matches this file and package only.

Move either pin later in a deliberate migration pull request that updates the
fixture lock, or the `check_demo` guard, together with the pin.

## Development-container regression check

From a host with Docker, Node and Task, run `task devcontainer:verify`. This uses
pinned Development Containers tooling to build `.devcontainer/devcontainer.json`,
run its post-create setup and execute the runtime verification tasks inside the
container. The same check gates releases. It tests the container configuration,
not GitHub Codespaces account provisioning or the hosted editor connection.

The default development target starts from the digest-pinned Living Proof
development image for Linux AMD64 and ARM64. It reuses Python 3.12, uv, Task,
and the shared proxy and certificate helpers. The only additional system tool
is jq for Verifier's pinned-input tests. The mounted workspace runs its own
locked setup at creation and uses its own `.venv` and current `src/`, not an
installed copy from the base image. Nested fixture checkouts also get their own
`.venv`; their locked sync never replaces Verifier's dependencies. Development Containers matches the
non-root `vscode` user's ID to the host without relaxing Git trust.

For a host that needs an additional CA, set `DEV_CA_BUNDLE` to an absolute PEM
path before opening the container or running `task devcontainer:verify`.
The build uses it as a temporary secret for apt; the development container
mounts it read-only for its existing Git and Python trust helper.

The host Task/Compose runtime, documentation image, and hallway
devcontainer and release image are unchanged. Their separate build paths do
not use the shared development base. Development runs identify their
producer as `dev`, never as a released Verifier version.
