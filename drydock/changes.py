"""Compare two package lists."""

from __future__ import annotations

from dataclasses import dataclass

# Shown first, in this order
IMPORTANT = (
    "bootc", "linux", "linux-firmware", "amd-ucode", "systemd", "glibc", "mesa", "vulkan-radeon",
    "plasma-desktop", "plasma-workspace", "kwin", "qt6-base", "pipewire", "networkmanager",
    "steam", "gamescope", "firefox",
)


@dataclass(frozen=True)
class Change:
    name: str
    old: str | None  # None = added
    new: str | None  # None = removed


@dataclass(frozen=True)
class Changes:
    """Each list has the important packages (kernel, Mesa, Plasma...) first, then by name."""

    updated: list[Change]
    added: list[Change]
    removed: list[Change]


def compare(old: dict[str, str], new: dict[str, str]) -> Changes:
    """What changes when going from the old list to the new one."""
    changed = [
        Change(name, old.get(name), new.get(name))
        for name in sorted(old.keys() | new.keys(), key=_order)
        if old.get(name) != new.get(name)
    ]
    return Changes(
        updated=[c for c in changed if c.old and c.new],
        added=[c for c in changed if not c.old],
        removed=[c for c in changed if not c.new],
    )


def _order(name: str) -> tuple[int, str]:
    return (IMPORTANT.index(name) if name in IMPORTANT else len(IMPORTANT), name)
