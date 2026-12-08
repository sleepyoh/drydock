import subprocess
from datetime import datetime, timedelta

import pytest

from drydock import builds

UNIT = """\
Id={unit}
ActiveState={active}
ExecMainStartTimestamp={start}
ExecMainExitTimestamp={end}
"""


@pytest.fixture
def server(monkeypatch):
    """Fake ssh. Set units[name] = (ActiveState, start, end); calls has the commands that ran."""

    class Server:
        calls = []
        units = {name: ("inactive", "", "") for name in builds.NAMES}
        code = 0

    def run(argv, **kwargs):
        Server.calls.append(argv[-1])
        blocks = [UNIT.format(unit=builds.UNITS[n], active=a, start=s, end=e) for n, (a, s, e) in Server.units.items()]
        return subprocess.CompletedProcess(argv, Server.code, "\n".join(blocks), "no such unit")

    monkeypatch.setattr("subprocess.run", run)
    return Server


def stamp(days=0):
    return f"@{int((datetime.now() - timedelta(days=days)).timestamp())}"


def test_status(server):
    server.units["b-a-kde"] = ("inactive", stamp(), stamp())
    server.units["f-kde"] = ("failed", stamp(), stamp())
    server.units["f-gnome"] = ("activating", stamp(), "")
    assert [(b.name, b.state) for b in builds.status()] == [
        ("b-a-kde", "ok"), ("b-a-gnome", "waiting"), ("b-a-niri", "waiting"), ("f-kde", "failed"), ("f-gnome", "running")
    ]
    assert builds.status()[0].finished.tzinfo


def test_status_waiting(server):
    server.units["b-a-kde"] = ("inactive", stamp(1), stamp(1))
    server.units["f-kde"] = ("failed", stamp(1), stamp(1))
    assert {b.state for b in builds.status()} == {"waiting"}


def test_start(server):
    builds.start("b-a-gnome")
    assert server.calls[-1] == "systemctl --user start --no-block build-bootc-arch-gnome.service"


def test_start_refuses(server):
    server.units["f-gnome"] = ("activating", stamp(), "")
    with pytest.raises(builds.BuildError, match="f-gnome build is running"):
        builds.start("b-a-kde")
    with pytest.raises(builds.BuildError):
        builds.start("b-a-kde; reboot")
    assert not any("start --no-block" in call for call in server.calls)


def test_errors(server):
    server.code = 255
    with pytest.raises(builds.BuildError, match="Can't reach"):
        builds.status()
    server.code = 1
    with pytest.raises(builds.BuildError, match="no such unit"):
        builds.status()


def test_log_command():
    command = builds.log_command("f-kde")
    assert command[0] == "ssh" and "-u build-fedora-kde.service -f" in command[-1]
