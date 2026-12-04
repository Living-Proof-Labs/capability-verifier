# SPDX-License-Identifier: Apache-2.0
"""The release-archive check refuses a verifier that is not the installed archive (#396).

The archive checks now run in the shared Living Proof image, which bundles its own copy of
the verifier. A check that only compared versions could pass on that copy or on the source
tree, so the script also requires the imported module to live inside the environment that
the archive was installed into.
"""

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".github" / "scripts" / "check_installed_distribution.py"


@pytest.fixture(scope="module")
def check():
    spec = importlib.util.spec_from_file_location("check_installed_distribution", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_module_inside_the_fresh_environment_is_the_installed_archive(check, tmp_path):
    module = tmp_path / "venv/lib/python3.12/site-packages/capability_verifier/__init__.py"
    module.parent.mkdir(parents=True)
    module.touch()
    assert check.require_inside(str(module), str(tmp_path / "venv")) == module.resolve()


def test_the_source_checkout_cannot_stand_in_for_the_installed_archive(check, tmp_path):
    source = ROOT / "src" / "capability_verifier" / "__init__.py"
    with pytest.raises(SystemExit, match="is not inside the environment"):
        check.require_inside(str(source), str(tmp_path / "venv"))


def test_a_copy_bundled_in_another_environment_is_refused(check, tmp_path):
    bundled = tmp_path / "image/venv/lib/python3.12/site-packages/capability_verifier/__init__.py"
    bundled.parent.mkdir(parents=True)
    bundled.touch()
    with pytest.raises(SystemExit, match="is not inside the environment"):
        check.require_inside(str(bundled), str(tmp_path / "fresh"))


def test_a_symlink_out_of_the_environment_does_not_count_as_inside(check, tmp_path):
    outside = tmp_path / "bundled" / "capability_verifier"
    outside.mkdir(parents=True)
    (outside / "__init__.py").touch()
    site = tmp_path / "venv/lib/python3.12/site-packages"
    site.mkdir(parents=True)
    (site / "capability_verifier").symlink_to(outside)
    with pytest.raises(SystemExit, match="is not inside the environment"):
        check.require_inside(str(site / "capability_verifier/__init__.py"), str(tmp_path / "venv"))
