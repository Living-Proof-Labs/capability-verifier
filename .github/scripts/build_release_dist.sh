#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
version=$1
out=$(realpath -m "$2")
[[ "$version" =~ ^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]]
test ! -e "$out"
source_tree=$(mktemp -d)
trap 'rm -rf "$source_tree"' EXIT
git archive HEAD | tar -x -C "$source_tree"
export SOURCE_DATE_EPOCH
SOURCE_DATE_EPOCH=$(git show -s --format=%ct HEAD)
# Only the exported release copy receives the version selected by semantic-release.
test "$(grep -cx 'version = "0.0.0"' "$source_tree/pyproject.toml")" = 1
sed -i "s/^version = \"0.0.0\"$/version = \"$version\"/" "$source_tree/pyproject.toml"
uv --no-config build "$source_tree" --out-dir "$out"
bash .github/scripts/check_release_dist.sh "$out" "$version"
