# SPDX-License-Identifier: Apache-2.0
"""Exercise installer failure handling without requiring a Docker daemon."""

import hashlib
import io
import json
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


class DevcontainerBuildTests(unittest.TestCase):
    def run_installer(self, *, corrupt=False, download_fails=False, arch="x86_64", malformed=False):
        command = (ROOT / "tools/install_task.sh").read_text()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            with tarfile.open(source, "w:gz") as archive:
                payload = b"#!/bin/sh\necho fixture\n"
                info = tarfile.TarInfo("task")
                info.size = len(payload)
                archive.addfile(info, io.BytesIO(payload))
            if malformed:
                source.write_bytes(b"not a tar archive")
            expected = hashlib.sha256(source.read_bytes()).hexdigest()
            for digest in (
                "680859dbb4d881a9c72d4d9a8f510825450849af8567deacd7302c01124416fb",
                "d7189d439d4a6058e39e1b2acd7c8b27acd4856691b408f23b242e4294e1df5b",
            ):
                command = command.replace(digest, expected)
            if corrupt:
                source.write_bytes(source.read_bytes() + b"corrupted")
            download = (
                "return 22"
                if download_fails
                else f'while [ "$1" != "-o" ]; do shift; done; cp "{source}" "$2"'
            )
            command = f"uname() {{ echo {arch}; }}\ncurl() {{ {download}; }}\n" + command
            result = subprocess.run(
                ["sh", "-c", command, "fixture", str(root)],
                capture_output=True,
                text=True,
                check=False,
            )
            return result.returncode, (root / "task").exists()

    def test_matching_archives_install(self):
        for arch in ("x86_64", "aarch64"):
            self.assertEqual(self.run_installer(arch=arch), (0, True))

    def test_corrupt_archive_is_never_installed(self):
        code, installed = self.run_installer(corrupt=True)
        self.assertNotEqual(code, 0)
        self.assertFalse(installed)

    def test_malformed_archive_is_never_installed(self):
        code, installed = self.run_installer(malformed=True)
        self.assertNotEqual(code, 0)
        self.assertFalse(installed)

    def test_failed_download_is_never_installed(self):
        code, installed = self.run_installer(download_fails=True)
        self.assertNotEqual(code, 0)
        self.assertFalse(installed)

    def test_unsupported_architecture_refuses(self):
        self.assertEqual(self.run_installer(arch="unknown"), (1, False))

    def test_shared_installer_keeps_bounded_fetch_and_digest_guards(self):
        script = (ROOT / "tools/install_task.sh").read_text()
        self.assertIn("--retry 2 --retry-all-errors", script)
        self.assertIn("--max-time 90 --retry-max-time 180", script)
        self.assertIn("sha256sum --check --strict", script)
        self.assertNotIn("--insecure", script)
        dockerfile = (ROOT / "Dockerfile").read_text()
        self.assertIn("sh /tmp/install_task.sh && rm", dockerfile)
        self.assertNotIn("install-task.sh", dockerfile)

    def test_runtime_image_installs_jq(self):
        dockerfile = (ROOT / "Dockerfile").read_text()
        runtime = dockerfile.split("AS runtime", 1)[1].split("AS development", 1)[0]
        installs = [
            line.strip()
            for line in runtime.splitlines()
            if "apt-get install" in line and not line.lstrip().startswith("#")
        ]
        self.assertEqual(len(installs), 1)
        packages = installs[0].split("install -y --no-install-recommends ", 1)[1]
        packages = packages.split(" && ", 1)[0].split()
        self.assertIn("jq", packages)

    def test_default_devcontainer_reuses_runtime(self):
        config = json.loads((ROOT / ".devcontainer/devcontainer.json").read_text())
        self.assertEqual(config["build"]["dockerfile"], "../Dockerfile")
        self.assertEqual(config["build"]["target"], "development")
        self.assertEqual(config["remoteUser"], "developer")
        self.assertTrue(config["updateRemoteUserUID"])
        self.assertEqual(config["containerEnv"]["LIVINGPROOF_VERIFIER_VERSION"], "dev")
        self.assertEqual(config["postCreateCommand"], "task -t Taskfile.runtime.yml setup")

    def test_release_waits_for_devcontainer(self):
        workflow = (ROOT / ".github/workflows/verify.yml").read_text()
        self.assertIn("task devcontainer:verify", workflow)
        needs = yaml.safe_load(workflow)["jobs"]["release"]["needs"]
        for job in ("verify", "report", "report-results", "documentation", "devcontainer"):
            self.assertIn(job, needs)
        taskfile = (ROOT / "Taskfile.yml").read_text()
        self.assertIn("@devcontainers/cli@0.90.0 up", taskfile)
        self.assertIn("@devcontainers/cli@0.90.0 exec", taskfile)
