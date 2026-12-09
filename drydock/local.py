"""The image on this PC: the image repo folder's just recipes, and the test VM's disk image."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

FOLDER = Path.home() / "Documents/Projekt/bootc linux/Arch/bootc-arch"


def available() -> bool:
    """The image repo is on this PC. Without it the window has no local buttons."""
    return (FOLDER / "Justfile").is_file()


def disk_time() -> datetime | None:
    """When the disk image was last written to, None if there isn't one."""
    try:
        return datetime.fromtimestamp((FOLDER / "bootable.img").stat().st_mtime).astimezone()
    except OSError:
        return None


# Commands to run, as argument lists. The window runs them and shows their output.


def _just(*args: str) -> list[str]:
    return ["just", "--justfile", str(FOLDER / "Justfile"), *args]


def flavors() -> list[str]:
    """The image's flavors (folders in flavors/), kde first. Just kde if the folder can't be read."""
    try:
        names = sorted(p.name for p in (FOLDER / "flavors").iterdir() if p.is_dir())
    except OSError:
        return ["kde"]
    return sorted(names, key=lambda name: name != "kde") or ["kde"]


def _just_steps(flavor: str, *steps: str) -> list[str]:
    """Several just recipes for one flavor, each only if the one before worked."""
    # separate calls: "just build rechunk" would build a flavor called rechunk
    script = " && ".join(f'"$@" {step} "$FLAVOR"' for step in steps)
    return ["sh", "-c", f'FLAVOR="$1"; shift; {script}', "sh", flavor, *_just()]


def build_command(flavor: str) -> list[str]:
    return _just_steps(flavor, "build", "rechunk")


def build_push_command(flavor: str) -> list[str]:
    return _just_steps(flavor, "build", "rechunk", "push")


def push_command(flavor: str) -> list[str]:
    return _just("push", flavor)


def disk_command(flavor: str) -> list[str]:
    """Replaces the disk image if there is one."""
    return _just("disk-image", flavor)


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
