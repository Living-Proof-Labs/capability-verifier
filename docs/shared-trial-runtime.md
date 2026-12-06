<!-- SPDX-License-Identifier: Apache-2.0 -->

# Shared runtime for reusable trials

`walk-hallway.yml` and `scenario.yml` take one required `livingproof-image`
input: a published Living Proof release image by tag and OCI index digest.
The evidence, verification, media, report and comment jobs use it; the
optional robot repository check still tests the source checkout separately.

The image tag is not a package version. The verification lock identifies the
expected Verifier, simulator and Reporter versions, which must match the
installed distributions. Verifier runs from the image, not the workflow
checkout. The workflow still checks the robot revision and builds just that
adapter without changing the image's Python dependencies. The image must
provide Git for pinned source fetches, uv for declared evaluator environments,
and the dependencies required for the selected adapter and recordings. The trial
checks the runner installed in the image against its evidence lock, not the
robot checkout's independent development lock.

The report artifact contains `runtime-packages.json` with the checked Verifier
and Reporter versions. Evidence retains the existing image record with the
digest observed by the runner. Local `definition run` remains a checkout
replay and does not require the hosted runtime input.

When updating a caller, pass `livingproof-image` instead of `verifier-image`
and `reporter-image` and align the package locks with the image. Do not change a
lock simply to make the version check pass; verify the real trial and report.
