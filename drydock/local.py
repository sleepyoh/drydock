"""The image on this PC: the sleepy-arch folder's just recipes, and the test VM's disk image."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

FOLDER = Path.home() / "Documents/Projekt/bootc linux/Arch/sleepy-arch"


def disk_time() -> datetime | None:
    """When the disk image was last written to, None if there isn't one."""
    try:
        return datetime.fromtimestamp((FOLDER / "bootable.img").stat().st_mtime).astimezone()
    except OSError:
        return None


# Commands to run, as argument lists. The window runs them and shows their output.


def _just(*args: str) -> list[str]:
    return ["just", "--justfile", str(FOLDER / "Justfile"), *args]


def build_command() -> list[str]:
    # two calls: "just build rechunk" would build an image called rechunk
    return ["sh", "-c", '"$@" build && "$@" rechunk', "sh", *_just()]


def build_push_command() -> list[str]:
    return ["sh", "-c", '"$@" build && "$@" rechunk && "$@" push', "sh", *_just()]


def push_command() -> list[str]:
    return _just("push")


def disk_command() -> list[str]:
    """Replaces the disk image if there is one."""
    return _just("disk-image")


def delete_disk_command() -> list[str]:
    """Deletes the same files as just disk-image does before it makes a new one."""
    names = ("img", "qcow2", "img.efinvramstate", "img.tpmstate")
    return ["rm", "-rf", *(str(FOLDER / f"bootable.{name}") for name in names)]


def clean_command() -> list[str]:
    """Old unnamed images and all build containers, also those of a build that's running."""
    return ["podman", "system", "prune", "--force", "--build", "--filter", "until=24h"]


def vm_command() -> list[str]:
    """Runs until the VM is shut down."""
    return _just("run-vm")
