import subprocess
from datetime import datetime, timedelta

import pytest

from drydock import builds

UNIT = """\
Id=build-{name}.service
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
        blocks = [UNIT.format(name=n, active=a, start=s, end=e) for n, (a, s, e) in Server.units.items()]
        return subprocess.CompletedProcess(argv, Server.code, "\n".join(blocks), "no such unit")

    monkeypatch.setattr("subprocess.run", run)
    return Server


def stamp(days=0):
    return f"@{int((datetime.now() - timedelta(days=days)).timestamp())}"


def test_status(server):
    server.units["bootc-arch"] = ("inactive", stamp(), stamp())
    server.units["plasma"] = ("failed", stamp(), stamp())
    server.units["gnome"] = ("activating", stamp(), "")
    assert [(b.name, b.state) for b in builds.status()] == [
        ("bootc-arch", "ok"), ("plasma", "failed"), ("gnome", "running")
    ]
    assert builds.status()[0].finished.tzinfo


def test_status_waiting(server):
    server.units["bootc-arch"] = ("inactive", stamp(1), stamp(1))
    server.units["plasma"] = ("failed", stamp(1), stamp(1))
    assert {b.state for b in builds.status()} == {"waiting"}


def test_start(server):
    builds.start("bootc-arch")
    assert server.calls[-1] == "systemctl --user start --no-block build-bootc-arch.service"


def test_start_refuses(server):
    server.units["gnome"] = ("activating", stamp(), "")
    with pytest.raises(builds.BuildError, match="gnome build is running"):
        builds.start("bootc-arch")
    with pytest.raises(builds.BuildError):
        builds.start("bootc-arch; reboot")
    assert not any("start --no-block" in call for call in server.calls)


def test_errors(server):
    server.code = 255
    with pytest.raises(builds.BuildError, match="Can't reach"):
        builds.status()
    server.code = 1
    with pytest.raises(builds.BuildError, match="no such unit"):
        builds.status()


def test_log_command():
    command = builds.log_command("bootc-arch")
    assert command[0] == "ssh" and "-u build-bootc-arch.service -f" in command[-1]
