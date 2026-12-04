#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
dist=$(realpath "$1")
version=$2
[[ "$version" =~ ^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]]
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
root=$(git rev-parse --show-toplevel)
cd "$tmp"
unset PYTHONPATH
for suffix in py3-none-any.whl tar.gz; do
  filename="livingproof_verifier-$version"
  if [[ "$suffix" == tar.gz ]]; then filename+=".$suffix"; else filename+="-$suffix"; fi
  # Use the job interpreter so CI can prove 3.12 and 3.13 both install (#393).
  host_python=$(command -v python3)
  uv --no-config venv -q --python "$host_python" "$suffix"
  python="$tmp/$suffix/bin/python"
  uv --no-config pip install --python "$python" --default-index https://pypi.org/simple "$dist/$filename"
  uv --no-config pip check --python "$python"
  "$python" -I "$root/.github/scripts/check_installed_distribution.py" "$version"
  LIVINGPROOF_VERIFIER_VERSION="$version" "$python" -I -m capability_verifier.run \
    "$root/tests/fixtures/hallway/evidence-2.0.0/manifest.json" "$tmp/result-$suffix"
  test -f "$tmp/result-$suffix/judgments.json"
  host=$(sed -n 's/^ARG LIVINGPROOF_REF=v//p' "$root/Dockerfile")
  uv --no-config pip install --python "$python" --default-index https://pypi.org/simple "livingproof==$host"
  uv --no-config pip check --python "$python"
  "$tmp/$suffix/bin/livingproof" capability verify --help
done
