"""The image builds on the home server, over ssh."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from datetime import datetime

SERVER = "192.168.1.40"
# Short name in the menu -> the build's systemd user unit on the server.
# b- is bootc-arch (Arch), f- the Fedora images (sleepy-kde, sleepy-gnome).
UNITS = {
    "b-a-kde": "build-bootc-arch-kde.service",
    "b-a-gnome": "build-bootc-arch-gnome.service",
    "b-a-niri": "build-bootc-arch-niri.service",
    "f-kde": "build-fedora-kde.service",
    "f-gnome": "build-fedora-gnome.service",
}
NAMES = tuple(UNITS)
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", SERVER]
PROPERTIES = "Id,ActiveState,ExecMainStartTimestamp,ExecMainExitTimestamp"


class BuildError(Exception):
    """The server can't be reached, or a build can't start. The message is shown to the user."""


@dataclass(frozen=True)
class Build:
    name: str
    state: str  # "ok", "failed", "running" or "waiting" (hasn't run today)
    started: datetime | None  # timezone-aware
    finished: datetime | None


def status() -> list[Build]:
    """Today's builds, in the order of NAMES."""
    units = " ".join(UNITS.values())
    output = _ssh(f"systemctl --user show {units} -p {PROPERTIES} --timestamp=unix")
    found = {}
    for block in output.strip().split("\n\n"):
        unit = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        found[unit.get("Id")] = unit
    try:
        return [_build(name, found[UNITS[name]]) for name in NAMES]
    except (KeyError, ValueError) as e:
        raise BuildError("The server gave an unusable build status") from e


def _build(name: str, unit: dict[str, str]) -> Build:
    started, finished = _time(unit["ExecMainStartTimestamp"]), _time(unit["ExecMainExitTimestamp"])
    active = unit["ActiveState"]
    if active not in ("inactive", "failed"):  # a running oneshot service is "activating"
        return Build(name, "running", started, None)
    if finished and finished.date() != datetime.now().date():
        state = "waiting"
    elif active == "failed":
        state = "failed"
    else:
        state = "ok" if finished else "waiting"
    return Build(name, state, started, finished)


def _time(value: str) -> datetime | None:
    """systemd's @seconds in local time, None if it's empty."""
    return datetime.fromtimestamp(int(value.lstrip("@"))).astimezone() if value else None


def start(name: str) -> None:
    """Start a build and return at once. Raises BuildError if any build is already running."""
    if name not in NAMES:
        raise BuildError(f"There's no build called {name}")
    for build in status():
        if build.state == "running":
            raise BuildError(f"The {build.name} build is running. Wait until it's done")
    _ssh(f"systemctl --user start --no-block {UNITS[name]}")


def _ssh(command: str) -> str:
    try:
        result = subprocess.run(
            [*SSH, command], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20
        )
    except (OSError, subprocess.SubprocessError) as e:
        raise BuildError(f"Can't reach the server at {SERVER}") from e
    if result.returncode == 255:  # ssh's own errors
        raise BuildError(f"Can't reach the server at {SERVER}")
    if result.returncode != 0:
        raise BuildError(f"The server answered: {result.stderr.strip() or result.returncode}")
    return result.stdout


def log_command(name: str) -> list[str]:
    """Command that follows the build's log until it's stopped."""
    return [*SSH, f"journalctl --user -u {UNITS[name]} -f -n 50 -o cat"]
