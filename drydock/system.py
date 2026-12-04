"""The running system: which image it is, and the commands that change it. Reading needs no root."""

from __future__ import annotations

import configparser
import json
import re
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from drydock import registry
from drydock.progress import ON_PC

OS_RELEASE = Path("/etc/os-release")
CMDLINE = Path("/proc/cmdline")
DEPLOY = Path("/sysroot/state/deploy")
STAGED = Path("/run/composefs/staged-deployment")


class StateError(Exception):
    """This isn't a bootc system, or its state can't be read. The message is shown to the user."""


@dataclass(frozen=True)
class Running:
    built: datetime  # timezone-aware, from IMAGE_VERSION (YYYYMMDD.HHMM, UTC) in /etc/os-release
    tag: str  # the tag this PC tracks, from the .origin file: "latest" or "YYYYMMDD"
    digest: str  # manifest digest from the .origin file

    @property
    def tracks_latest(self) -> bool:
        return self.tag == "latest"

    def same_as(self, image: registry.Image) -> bool:
        """Pushing the same image again can change its digest, so the build time counts too."""
        return self.digest == image.digest or self.built == image.built


def running() -> Running:
    """Read which image is running and the tag it came from."""
    version = re.search(r'^IMAGE_VERSION="?([0-9.]+)', _read(OS_RELEASE), re.M)
    deployment = re.search(r"\bcomposefs\.digest=\S*:([0-9a-f]+)", _read(CMDLINE))
    if not version or not deployment:
        raise StateError("This PC isn't running a sleepy-arch image")
    try:
        origin = _origin(deployment[1])
        name = origin["origin"]["container-image-reference"].rpartition("/")[2]
        return Running(
            built=registry.parse_version(version[1]),
            tag=name.partition(":")[2] or "latest",
            digest=origin["image"]["manifest_digest"],
        )
    except (configparser.Error, KeyError, ValueError) as e:
        raise StateError("Can't read which image this PC is running") from e


def _origin(deployment: str) -> configparser.ConfigParser:
    origin = configparser.ConfigParser(interpolation=None)
    origin.read_string(_read(DEPLOY / deployment / f"{deployment}.origin"))
    return origin


def _read(path: Path) -> str:
    try:
        return path.read_text()
    except OSError as e:
        raise StateError(f"Can't read {path}") from e


def installed() -> dict[str, str]:
    """Installed packages: name -> version. bootc is built from source, so pacman doesn't list it."""
    try:
        text = ""
        for command in (["pacman", "-Q"], ["bootc", "--version"]):
            text += subprocess.run(command, capture_output=True, text=True, timeout=30, check=True).stdout
        return registry.parse_packages(text)
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        raise StateError("Can't read the installed packages") from e


def restart_pending() -> bool:
    """A new image waits for a restart. Doesn't notice a queued rollback."""
    return STAGED.exists()


def waiting_digest() -> str | None:
    """Manifest digest of the image that waits for a restart, None if there isn't one."""
    try:
        return _origin(json.loads(_read(STAGED))["depl_id"])["image"]["manifest_digest"]
    except (StateError, configparser.Error, KeyError, TypeError, ValueError):
        return None


# Commands to run, as argument lists. The window runs them and shows their output.


# Lists the image layers already on the PC (only root can read them), then runs bootc with its progress
# data on the normal output, because pkexec closes other channels. The option is experimental: if bootc
# no longer knows it (exit code 2), run the command without it.
PROGRESS = f'echo "{ON_PC}" $(ls /sysroot/composefs/streams); ' + '"$@" --progress-fd 3 3>/proc/self/fd/1; code=$?; [ $code -eq 2 ] && exec "$@"; exit $code'


def upgrade_command() -> list[str]:
    return ["pkexec", "sh", "-c", PROGRESS, "sh", "bootc", "upgrade"]


def switch_command(tag: str) -> list[str]:
    return ["pkexec", "sh", "-c", PROGRESS, "sh", "bootc", "switch", registry.reference(tag)]


def rollback_command() -> list[str]:
    return ["pkexec", "bootc", "rollback"]


def restart_command() -> list[str]:
    return ["systemctl", "reboot"]
