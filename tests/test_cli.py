from datetime import datetime

import pytest

from drydock import builds, cli, registry, system

BUILT = datetime(2026, 12, 3, 16, 5).astimezone()
LATER = datetime(2026, 12, 4, 17, 40).astimezone()


@pytest.fixture
def pc(monkeypatch):
    """This PC runs an older day's image; latest has a new kernel."""
    monkeypatch.setattr(system, "running", lambda: system.Running(BUILT, "20261203", "sha256:a"))
    monkeypatch.setattr(system, "installed", lambda: {"linux": "7.2-1"})
    monkeypatch.setattr(system, "restart_pending", lambda: True)
    latest = registry.Image("latest", "sha256:b", LATER, {"linux": "7.3-1", "nano": "8-1"})
    monkeypatch.setattr(registry, "image", lambda tag="latest": latest)
    monkeypatch.setattr(builds, "status", lambda: [builds.Build("bootc-arch", "ok", BUILT, LATER)])


def fail(error):
    def call(*args):
        raise error

    return call


def test_status(pc, capsys):
    assert cli.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "Not tracking latest: this PC stays on 3 Dec\n" in out
    assert "3 Dec 16:05" in out and "4 Dec 17:40  (update ready)" in out
    assert "waiting for a restart" in out and "bootc-arch build  ok" in out


def test_status_unreachable(pc, monkeypatch, capsys):
    monkeypatch.setattr(registry, "image", fail(registry.RegistryError("no registry")))
    monkeypatch.setattr(builds, "status", fail(builds.BuildError("no server")))
    assert cli.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "3 Dec 16:05" in out and "no registry" in out and "no server" in out


def test_changes(pc, capsys):
    assert cli.main(["changes"]) == 0
    out = capsys.readouterr().out
    assert "1 updated, 1 added, 0 removed" in out and "7.2-1  ->  7.3-1" in out
    assert cli.main(["changes", "20261203"]) == 1


def test_changes_without_package_list(pc, monkeypatch, capsys):
    image = registry.Image("20261202", "sha256:c", BUILT, None)
    monkeypatch.setattr(registry, "image", lambda tag: image)
    assert cli.main(["changes", "20261202", "20261203"]) == 1
    assert "2 Dec image has no package list" in capsys.readouterr().err
