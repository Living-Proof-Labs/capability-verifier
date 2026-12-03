# SPDX-License-Identifier: Apache-2.0
FROM ghcr.io/astral-sh/uv:0.12.23 AS uv
FROM python:3.12.12-slim-bookworm AS runtime
COPY --from=uv /uv /usr/local/bin/uv
# jq runs apply_resolved_pins.sh during pytest. The development target inherits it.
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates curl jq && rm -rf /var/lib/apt/lists/*
# Verify a pinned architecture-specific Task archive before installing it.
COPY tools/install_task.sh /tmp/install_task.sh
RUN --mount=type=secret,id=ca,required=false \
    if [ -s /run/secrets/ca ]; then export CURL_CA_BUNDLE=/run/secrets/ca; fi; \
    sh /tmp/install_task.sh && rm /tmp/install_task.sh
ARG SOURCE_COMMIT
ENV SOURCE_COMMIT=${SOURCE_COMMIT}
ARG LIVINGPROOF_VERIFIER_VERSION
ENV LIVINGPROOF_VERIFIER_VERSION=${LIVINGPROOF_VERIFIER_VERSION}
WORKDIR /app
ENV UV_PYTHON_DOWNLOADS=never PYTHONPATH=/app/src
COPY . .
RUN --mount=type=secret,id=ca,required=false \
    if [ -s /run/secrets/ca ]; then export SSL_CERT_FILE=/run/secrets/ca GIT_SSL_CAINFO=/run/secrets/ca; fi; \
    task -t Taskfile.runtime.yml setup
ENTRYPOINT ["task", "-t", "Taskfile.runtime.yml"]
CMD ["verify"]

# Shared development tooling only; the runtime/docs/hallway targets stay independent.
FROM ghcr.io/living-proof-labs/livingproof:2.2.20-development@sha256:cbb4193861a4f2d2a6bb7c73a218d8c4bd75791823eb09cd80e09689bfa6420c AS development
USER root
# jq is required by Verifier's pinned-input shell tests, not the shared base.
RUN --mount=type=secret,id=ca,required=false set -eu; \
    ca_dir=; \
    set --; \
    if [ -s /run/secrets/ca ]; then \
      ca_dir="$(mktemp -d)"; \
      chmod 755 "$ca_dir"; \
      export DEV_EXTRA_CA=/run/secrets/ca DEV_COMBINED_CA_BUNDLE="$ca_dir/bundle.crt"; \
      . /usr/local/bin/dev-ca-env.sh; \
      test "${SSL_CERT_FILE:-}" = "$DEV_COMBINED_CA_BUNDLE"; \
      chmod 644 "$SSL_CERT_FILE"; \
      set -- -o "Acquire::https::CAInfo=$SSL_CERT_FILE"; \
    fi; \
    apt-get "$@" -o APT::Update::Error-Mode=any update; \
    apt-get "$@" install -y --no-install-recommends jq; \
    if [ -n "$ca_dir" ]; then rm -r "$ca_dir"; fi; \
    rm -rf /var/lib/apt/lists/*
# A nested uv --directory must select the nested checkout's own environment.
ENV UV_PROJECT_ENVIRONMENT=.venv UV_PYTHON_DOWNLOADS=never
ENV PATH="/workspace/verifier/.venv/bin:${PATH}"
WORKDIR /workspace/verifier
USER vscode

# Browser tooling is isolated from the existing fixture runtime.
FROM runtime AS documentation
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/playwright
RUN uv run --locked --no-sync playwright install --with-deps chromium

# Hallway demo: one image for `docker run` locally, the devcontainer and walk-hallway.yml's
# evidence, verify and render jobs. The *_COMMIT defaults are the refs that
# livingproof-verification's verification lock names (robot, verifier, reporter); their uv.lock
# files are synced here so a run only links from the warm cache. Bump them with that lock.
FROM ghcr.io/astral-sh/uv:0.13.6@sha256:af22a52f5eafef3d78e551599d405c02df61919d18028f0cea8eda93bc9986d0 AS uv-hallway
FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS hallway
COPY --from=uv-hallway /uv /uvx /usr/local/bin/
# APT_MIRROR replaces deb.debian.org (e.g. https://cloudfront.debian.net behind a proxy that
# breaks deb.debian.org). Failed index downloads stop the build.
ARG APT_MIRROR=https://deb.debian.org
RUN set -eu; \
    sed -i -E "s#^URIs: https?://deb\.debian\.org/#URIs: ${APT_MIRROR%/}/#" /etc/apt/sources.list.d/debian.sources; \
    apt-get -o APT::Update::Error-Mode=any update; \
    apt-get install -y --no-install-recommends ca-certificates git jq libosmesa6; \
    rm -rf /var/lib/apt/lists/*
ARG LIVINGPROOF_REF=v1.4.9
ARG ROBOT_REPOSITORY=Living-Proof-Labs/livingproof-unitree-g1
ARG ROBOT_COMMIT=7cb7b576239c7db6f71db3b239d48912eda243db
ARG VERIFIER_COMMIT=be50e20ffed0beb18a6c6435e11333912ec48be3
ARG REPORTER_COMMIT=f084f252de3e5af91a8099eacfd805dec291e9ec
# The build fails unless these defaults are what the G1 hallway lock at
# livingproof-verification VERIFICATION_LOCK_COMMIT names (robot.commit and
# releases.verifier/reporter.commit): relock there, then bump all of them here together.
ARG VERIFICATION_LOCK_COMMIT=b747ae3fc136bb6ac80596e12e7a464f4fed8974
ARG VERIFICATION_LOCK_URL=https://raw.githubusercontent.com/Living-Proof-Labs/livingproof-verification/${VERIFICATION_LOCK_COMMIT}/verifications/unitree-g1-stock-mujoco-hallway.lock.json
ENV UV_PYTHON_DOWNLOADS=never UV_CACHE_DIR=/opt/uv-cache UV_LINK_MODE=copy \
    MUJOCO_GL=osmesa PYOPENGL_PLATFORM=osmesa \
    PATH=/opt/lpl/bin:$PATH
# Installed from /tmp/cv so uv pip reads its [tool.uv] override-dependencies (one
# livingproof-scenario-parameters URL for sim v3.2.5 and evaluator-scenario v1.5.3).
COPY pyproject.toml uv.lock /tmp/cv/
COPY src /tmp/cv/src
COPY tools/uv_release_retry.py /tmp/cv/uv_release_retry.py
RUN set -eu; \
    uv venv -q /opt/lpl; \
    (cd /tmp/cv && VIRTUAL_ENV=/opt/lpl python3 uv_release_retry.py pip install --no-cache -q \
      "livingproof @ git+https://github.com/Living-Proof-Labs/livingproof@${LIVINGPROOF_REF}" .); \
    rm -rf /tmp/cv; \
    python3 -c 'import sys, urllib.request; sys.stdout.buffer.write(urllib.request.urlopen(sys.argv[1], timeout=60).read())' \
      "$VERIFICATION_LOCK_URL" > /tmp/lock.json; \
    jq -e --arg robot "$ROBOT_REPOSITORY" --arg rc "$ROBOT_COMMIT" --arg vc "$VERIFIER_COMMIT" --arg pc "$REPORTER_COMMIT" \
      '.robot.repository == $robot and .robot.commit == $rc and .releases.verifier.commit == $vc and .releases.reporter.commit == $pc' \
      /tmp/lock.json >/dev/null \
      || { echo "pre-synced refs differ from $VERIFICATION_LOCK_URL:" >&2; \
           jq '{robot: .robot.commit, verifier: .releases.verifier.commit, reporter: .releases.reporter.commit}' /tmp/lock.json >&2; exit 1; }; \
    rm /tmp/lock.json; \
    presync() { \
      d="$(mktemp -d)"; git -C "$d" init -q; \
      git -C "$d" fetch -q --depth 1 "https://github.com/$1.git" "$2"; \
      git -C "$d" checkout -q FETCH_HEAD; \
      (cd "$d" && uv sync --locked -q); rm -rf "$d"; \
    }; \
    presync "$ROBOT_REPOSITORY" "$ROBOT_COMMIT"; \
    presync Living-Proof-Labs/capability-verifier "$VERIFIER_COMMIT"; \
    presync Living-Proof-Labs/livingproof-capability-report "$REPORTER_COMMIT"; \
    uv run --no-project -q --with packaging==26.3 -- true; \
    chmod -R a+rwX /opt/uv-cache; \
    useradd --uid 1000 --create-home --shell /bin/bash lpl; \
    mkdir -p /work && chown lpl:lpl /work
# A `-u $(id -u):$(id -g)` run may have no passwd entry; git needs a writable HOME and
# must trust the bind-mounted checkout whoever owns it.
ENV HOME=/tmp GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0=*
USER lpl
WORKDIR /work
ENTRYPOINT ["livingproof"]
CMD ["--help"]

# Plain docker build keeps the original runtime as its default output.
FROM runtime AS default
