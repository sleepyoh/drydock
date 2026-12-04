"""Download progress from the commands in system.py: the layers already on the PC, then bootc's JSON lines."""

from __future__ import annotations

import json
from collections import deque

ON_PC = "drydock-on-pc:"  # the line system.py prints before bootc starts


class Progress:
    def __init__(self):
        self.layers: dict[str, int] = {}  # all layers in the image: ID -> size. Empty = not known
        self.on_pc: set[str] = set()  # IDs. Empty = not known
        self.finished = 0  # downloaded layers
        self.active: dict[str, tuple[int, int]] = {}  # layer -> bytes, total bytes
        self.done_bytes = 0
        self.recent: deque[tuple[float, int]] = deque()  # time, bytes downloaded

    def feed(self, line: str, now: float) -> bool:
        """Read a line of output. False if it isn't progress, but text for the log."""
        if line.startswith(ON_PC):
            self.on_pc = {n.removeprefix("oci-layer-") for n in line.split() if n.startswith("oci-layer-")}
            return True
        if not line.startswith("{"):
            return False
        try:
            event = json.loads(line)
            if event["type"] != "ProgressBytes":
                return True
            active = {t["id"]: (t["bytes"], t["bytesTotal"]) for t in event["subtasks"]}
            finished = event["steps"]
        except (ValueError, KeyError, TypeError):
            return False
        # a layer that's no longer listed has finished
        self.done_bytes += sum(total for layer, (_, total) in self.active.items() if layer not in active)
        self.active, self.finished = active, finished
        self.recent.append((now, self.downloaded))
        while now - self.recent[0][0] > 5:
            self.recent.popleft()
        return True

    @property
    def downloaded(self) -> int:
        return self.done_bytes + sum(done for done, _ in self.active.values())

    @property
    def new(self) -> list[int]:
        """Sizes of the layers to download. Empty if not known."""
        return [size for layer, size in self.layers.items() if layer not in self.on_pc] if self.on_pc else []

    @property
    def installing(self) -> bool:
        """Everything is downloaded."""
        return bool(self.new) and self.finished >= len(self.new)

    @property
    def percent(self) -> int | None:
        """None if it can't be told."""
        if not self.new or self.installing:
            return None
        return min(99, 100 * self.downloaded // max(1, sum(self.new)))

    @property
    def text(self) -> str:
        if self.installing:
            return "Installing…"
        if not self.recent:
            return "Starting…"
        (t0, b0), (t1, b1) = self.recent[0], self.recent[-1]
        speed = f",  {(b1 - b0) / (t1 - t0) / 1e6:.0f} MB/s" if t1 > t0 else ""
        if not self.new:
            return f"Downloaded {_size(self.downloaded)}{speed}"
        return (
            f"{self.finished} of {len(self.new)} new layers ({len(self.layers)} in total),  "
            f"{_size(self.downloaded)} of {_size(sum(self.new))}{speed}"
        )


def _size(n: int) -> str:
    return f"{n / 1e9:.2f} GB" if n >= 1e9 else f"{n / 1e6:.0f} MB"
