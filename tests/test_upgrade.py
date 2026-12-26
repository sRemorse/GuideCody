"""Runs the real upgrade.sh in throwaway repositories, with a stand-in for setup.sh."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "upgrade.sh"
pytestmark = pytest.mark.skipif(os.geteuid() != 0, reason="upgrade.sh needs root")


def git(folder, *arguments):
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    return subprocess.run(["git", *identity, *arguments], cwd=folder, check=True, capture_output=True,
                          text=True).stdout.strip()


def release(origin, number, works=True):
    (origin / "version").write_text(str(number))
    (origin / "setup.sh").write_text(f"#!/bin/bash\necho setup {number} >> ../setups\n{'true' if works else 'false'}\n")
    (origin / "setup.sh").chmod(0o755)
    git(origin, "add", "-A")
    git(origin, "commit", "-qm", f"Release {number}")


@pytest.fixture
def copies(tmp_path):
    origin = tmp_path / "origin"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    shutil.copy(SCRIPT, origin / "upgrade.sh")
    release(origin, 1)
    git(tmp_path, "clone", "-q", str(origin), "installed")
    return origin, tmp_path / "installed"


def upgrade(installed):
    done = subprocess.run(["./upgrade.sh"], cwd=installed, capture_output=True, text=True)
    setups = installed.parent / "setups"
    return done, (installed / "version").read_text(), setups.read_text().split("\n")[:-1] if setups.exists() else []


def test_pulls_main_and_sets_up(copies):
    origin, installed = copies
    release(origin, 2)
    done, version, setups = upgrade(installed)
    assert done.returncode == 0 and "Release 2" in done.stdout
    assert version == "2" and setups == ["setup 2"]
    assert "already the newest" in upgrade(installed)[0].stdout


def test_goes_back_when_the_new_version_fails(copies):
    origin, installed = copies
    release(origin, 2, works=False)
    done, version, setups = upgrade(installed)
    assert done.returncode == 1 and version == "1" and setups == ["setup 2", "setup 1"]


def test_leaves_local_changes_alone(copies):
    origin, installed = copies
    release(origin, 2)
    (installed / "version").write_text("mine")
    done, version, setups = upgrade(installed)
    assert done.returncode == 1 and version == "mine" and setups == []
