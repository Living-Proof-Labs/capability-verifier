<!-- SPDX-License-Identifier: Apache-2.0 -->

# Living Proof image consumer smoke

Capability Verifier uses the released Living Proof 2.2.6 image for a separate
compatibility check. The image digest pins both native Linux platforms. It
already includes Capability Report 4.0.19 and Common 1.0.51. The workflow
does not install or update packages in that image.

One job generates bundles with the existing retained Unitree G1 evidence and
synthetic grader. The AMD64 and ARM64 jobs read the same artifact, check the
installed versions and plugin, then run `livingproof capability report render`
with no network and a read-only container. They check both JSON and HTML for
the no-grade, PASS and FAIL cases. Refused fixture cases must not emit a bundle.
This tests reporting interoperability, not a new simulation, robot judgment or
certification. The existing tests, dependencies, scenario locks and hallway
image remain unchanged.

To repeat on a native Linux host with Docker, Python 3.12 and uv:

```sh
python tools/uv_release_retry.py sync --locked --no-dev --no-python-downloads
SOURCE_COMMIT="$(git rev-parse HEAD)" LIVINGPROOF_VERIFIER_VERSION=dev PYTHONPATH=src \
  uv run --locked --no-dev --no-sync python tools/consumer_smoke.py /tmp/verifier-image-fixtures
bash tools/smoke_livingproof_image.sh amd64 /tmp/verifier-image-fixtures /tmp/verifier-image-result
```

Use `arm64` on a native ARM64 host and fresh paths for each run.
