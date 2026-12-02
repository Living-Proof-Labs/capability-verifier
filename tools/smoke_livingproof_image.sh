#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# This checks render interoperability, not a new simulation or capability judgment.
set -euo pipefail

arch=${1:?Expected native AMD64 or ARM64}
fixtures=$(cd -- "${2:?Expected the retained smoke fixture output}" && pwd -P)
output=${3:?Expected a fresh output directory}
image=ghcr.io/living-proof-labs/livingproof:2.2.10@sha256:758979daf94f5ba4afec8fabaf89db4a30ee4982627ae2403ad1e17e9d0c2e4d
case "$(uname -m):$arch" in
  x86_64:amd64 | aarch64:arm64) ;;
  *) echo "Runner is not native $arch" >&2; exit 2 ;;
esac

python3 -I - "$fixtures" <<'PY'
import json
from pathlib import Path
import sys

root = Path(sys.argv[1])
rows = json.loads((root / "results.json").read_text())
accepted = {"none": None, "pass": "PASS", "fail": "FAIL"}
refused = {"missing", "refused", "error", "dependency", "wrong-reference"}
assert set(rows) == {"none", "PASS", "FAIL"} | refused
for mode, grade in accepted.items():
    source = root / mode / "bundle" / "manifest.json"
    assert source.is_file() and not source.is_symlink(), mode
    assert rows["none" if grade is None else grade]["grade"] == grade, mode
for mode in refused:
    assert rows[mode]["refused"] and rows[mode]["output_exists"] is False, mode
    assert not (root / mode).exists(), mode
PY

mkdir -- "$output"
output=$(cd -- "$output" && pwd -P)
docker pull --platform "linux/$arch" "$image"
test "$(docker image inspect "$image" --format '{{.Os}}/{{.Architecture}}')" = "linux/$arch"

offline=(
  --rm --pull never --network none --read-only
  --cap-drop ALL --security-opt no-new-privileges
  --platform "linux/$arch" --user "$(id -u):$(id -g)"
  --tmpfs /tmp:rw,noexec,nosuid,nodev,size=32m
  -e PYTHONDONTWRITEBYTECODE=1
)
docker run "${offline[@]}" -i --entrypoint /opt/livingproof/bin/python "$image" -I - \
  > "$output/runtime.json" <<'PY'
from importlib.metadata import distribution
import json
from pathlib import Path
import platform

expected = {"livingproof": "2.2.10", "livingproof-capability-report": "5.0.5", "livingproof-common": "1.0.51"}
observed = {}
for name, version in expected.items():
    package = distribution(name)
    path = Path(package.locate_file("")).resolve()
    assert path.is_relative_to("/opt/livingproof") and package.version == version, (name, path)
    observed[name] = package.version
report, = (entry for entry in distribution("livingproof-capability-report").entry_points
           if entry.group == "livingproof.capability.commands" and entry.name == "report")
assert callable(report.load())
print(json.dumps({"machine": platform.machine(), "versions": observed, "plugin": report.value}))
PY

for case in none pass fail; do
  for format in json html; do
    docker run "${offline[@]}" -v "$fixtures:/fixtures:ro" -v "$output:/out:rw" "$image" \
      capability report render "/fixtures/$case/bundle/manifest.json" \
      --format "$format" -o "/out/$case.$format"
  done
done

python3 -I - "$output" "$arch" "$image" <<'PY'
import json
from pathlib import Path
import sys

out, arch, image = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
runtime = json.loads((out / "runtime.json").read_text())
assert runtime["machine"] == {"amd64": "x86_64", "arm64": "aarch64"}[arch], runtime
for mode, grade in {"none": None, "pass": "PASS", "fail": "FAIL"}.items():
    report = json.loads((out / f"{mode}.json").read_text())
    assert report["summaries"][0].get("grade") == grade, (mode, grade)
    assert "<html" in (out / f"{mode}.html").read_text().lower(), mode
runtime["image"] = image
(out / "runtime.json").write_text(json.dumps(runtime, indent=2) + "\n")
print(f"Native {arch}: verified installed runtime and rendered no grade, PASS and FAIL offline")
PY
