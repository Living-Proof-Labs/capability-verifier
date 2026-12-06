#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Shared by the runtime and inherited development/documentation images.
set -eu
case "$(uname -m)" in
  x86_64) arch=amd64; digest=680859dbb4d881a9c72d4d9a8f510825450849af8567deacd7302c01124416fb ;;
  aarch64|arm64) arch=arm64; digest=d7189d439d4a6058e39e1b2acd7c8b27acd4856691b408f23b242e4294e1df5b ;;
  *) echo 'Task bootstrap: unsupported architecture' >&2; exit 1 ;;
esac
archive="task_linux_${arch}.tar.gz"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT HUP INT TERM
printf 'Fetching Task v3.54.0 %s (SHA-256 %s)\n' "$arch" "$digest"
curl --fail --show-error --location --retry 2 --retry-all-errors \
  --connect-timeout 15 --max-time 90 --retry-max-time 180 \
  --write-out 'Task fetch HTTP %{http_code}; bytes %{size_download}\n' \
  "https://github.com/go-task/task/releases/download/v3.54.0/$archive" -o "$work/$archive"
printf '%s  %s\n' "$digest" "$work/$archive" | sha256sum --check --strict
tar -xzf "$work/$archive" -C "$work" task
install -m 0755 "$work/task" "${1:-/usr/local/bin}/task"
