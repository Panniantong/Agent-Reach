"""Version numbers stay in step, and install guides never pin an old release."""
import re
from pathlib import Path

import pytest

from agent_reach import __version__

ROOT = Path(__file__).resolve().parents[1]
PINNED_ARCHIVE = re.compile(r"(?:archive/refs/tags|releases/download)/v\d+\.\d+\.\d+")


def _read(name):
    return (ROOT / name).read_text("utf-8")


def test_package_version_matches_pyproject():
    declared = re.search(r'^version = "([^"]+)"', _read("pyproject.toml"), re.M)
    assert declared and declared.group(1) == __version__


def test_changelog_has_current_version():
    assert f"## [{__version__}]" in _read("CHANGELOG.md")


@pytest.mark.parametrize("name", ["llms.txt", "README.md", "docs/install.md", "docs/update.md"])
def test_install_guides_do_not_pin_a_release(name):
    assert not PINNED_ARCHIVE.findall(_read(name))
