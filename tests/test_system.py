import subprocess
from datetime import datetime, timezone

import pytest

from drydock import system

ORIGIN = """\
[origin]
container-image-reference = ostree-unverified-image:docker://192.168.1.10:5000/bootc-arch-kde{tag}

[boot]
boot_type = bls

[image]
manifest_digest = sha256:d2c7dfcb
"""


@pytest.fixture
def root(tmp_path, monkeypatch):
    """A fake booted image tracking latest."""
    (tmp_path / "os-release").write_text("ID=arch\nIMAGE_ID=bootc-arch-kde\nIMAGE_VERSION=20261204.1636\n")
    (tmp_path / "cmdline").write_text("initrd=\\x rw composefs.digest=v1-sha512-12:def2d0 quiet\n")
    (tmp_path / "def2d0").mkdir()
    (tmp_path / "def2d0" / "def2d0.origin").write_text(ORIGIN.format(tag=":latest"))
    monkeypatch.setattr(system, "OS_RELEASE", tmp_path / "os-release")
    monkeypatch.setattr(system, "CMDLINE", tmp_path / "cmdline")
    monkeypatch.setattr(system, "DEPLOY", tmp_path)
    monkeypatch.setattr(system, "STAGED", tmp_path / "staged")
    return tmp_path


def test_running(root):
    running = system.running()
    assert running.built == datetime(2026, 12, 4, 16, 36, tzinfo=timezone.utc)
    assert (running.tag, running.digest) == ("latest", "sha256:d2c7dfcb")
    assert running.tracks_latest


@pytest.mark.parametrize("tag, expected", [(":20261202", "20261202"), ("", "latest")])
def test_running_other_tags(root, tag, expected):
    (root / "def2d0" / "def2d0.origin").write_text(ORIGIN.format(tag=tag))
    assert system.running().tag == expected


def test_running_errors(root):
    (root / "def2d0" / "def2d0.origin").write_text("[origin]\n")
    with pytest.raises(system.StateError):
        system.running()
    (root / "cmdline").write_text("rw quiet\n")
    with pytest.raises(system.StateError, match="isn't running"):
        system.running()


def test_restart_pending(root):
    assert not system.restart_pending()
    (root / "staged").touch()
    assert system.restart_pending()


def test_waiting_digest(root):
    assert system.waiting_digest() is None
    (root / "staged").write_text('{"depl_id":"def2d0","finalization_locked":false}')
    assert system.waiting_digest() == "sha256:d2c7dfcb"
    (root / "staged").write_text("{}")
    assert system.waiting_digest() is None


def test_installed(monkeypatch):
    output = {"pacman": "linux 7.3.6.arch1-2\nmesa 1:26.2.0-1\n", "bootc": "bootc 1.17.5\n"}
    monkeypatch.setattr("subprocess.run", lambda c, **k: subprocess.CompletedProcess(c, 0, output[c[0]]))
    assert system.installed() == {"linux": "7.3.6.arch1-2", "mesa": "1:26.2.0-1", "bootc": "1.17.5"}


def test_tracked(root):
    assert system.tracked() == ("192.168.1.10:5000", "bootc-arch-kde", "latest")
    (root / "def2d0" / "def2d0.origin").write_text(ORIGIN.format(tag=":20261202"))
    assert system.tracked() == ("192.168.1.10:5000", "bootc-arch-kde", "20261202")


@pytest.mark.parametrize(
    "reference, expected",
    [
        ("ostree-unverified-image:docker://192.168.1.10:5000/bootc-arch-niri:latest", ("192.168.1.10:5000", "bootc-arch-niri", "latest")),
        ("ostree-unverified-registry:192.168.1.10:5000/bootc-arch-gnome", ("192.168.1.10:5000", "bootc-arch-gnome", "latest")),
        ("docker://ghcr.io/sleepyoh/bootc-arch-gnome:20261202", ("ghcr.io", "sleepyoh/bootc-arch-gnome", "20261202")),
        ("docker://ghcr.io/sleepyoh/bootc-arch-kde@sha256:abc", ("ghcr.io", "sleepyoh/bootc-arch-kde", "latest")),
    ],
)
def test_split(reference, expected):
    assert system._split(reference) == expected


def test_commands(root):
    sh = ["pkexec", "sh", "-c", system.PROGRESS, "sh"]
    assert system.upgrade_command() == [*sh, "bootc", "upgrade"]
    image = "192.168.1.10:5000/bootc-arch-kde:20261202"
    assert system.switch_command("20261202") == [*sh, "bootc", "switch", image]
    assert system.rollback_command() == ["pkexec", "bootc", "rollback"]
    assert system.restart_command() == ["systemctl", "reboot"]
