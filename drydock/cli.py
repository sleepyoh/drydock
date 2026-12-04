"""Command-line interface."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime

from drydock import __version__, builds, changes, registry, system


class CliError(Exception):
    pass


def _when(time: datetime) -> str:
    """Local time like 3 Dec 16:05."""
    time = time.astimezone()
    return f"{time.day} {time:%b %H:%M}"


def _day(tag: str) -> str:
    """A dated tag like 3 Dec. Other tags stay as they are."""
    try:
        day = datetime.strptime(tag, "%Y%m%d")
    except ValueError:
        return tag
    return f"{day.day} {day:%b}"


# ---------------------------------------------------------------- commands


def cmd_status(args) -> int:
    running = None
    try:
        running = system.running()
        if not running.tracks_latest:
            print(f"Not tracking latest: this PC stays on {_day(running.tag)}")
        print(f"Running  {_when(running.built)}")
    except system.StateError as e:
        print(f"Running  {e}")
    try:
        latest = registry.image()
        note = ""
        if running:
            note = "  (up to date)" if running.same_as(latest) else "  (update ready)"
        print(f"Latest   {_when(latest.built)}{note}")
    except registry.RegistryError as e:
        print(f"Latest   {e}")
    if system.restart_pending():
        print("A new image is waiting for a restart")
    print()
    try:
        for build in builds.status():
            time = build.started if build.state == "running" else build.finished
            print(f"{build.name + ' build':<14}{build.state:<9}{_when(time) if time else ''}".rstrip())
    except builds.BuildError as e:
        print(f"Server builds: {e}")
    return 0


def cmd_changes(args) -> int:
    if len(args.days) not in (0, 2):
        raise CliError("give two days to compare, or none to compare this PC with latest")
    old = _packages(args.days[0]) if args.days else system.installed()
    new = _packages(args.days[1] if args.days else "latest")
    result = changes.compare(old, new)
    print(f"{len(result.updated)} updated, {len(result.added)} added, {len(result.removed)} removed")
    everything = result.updated + result.added + result.removed
    width = max((len(c.name) for c in everything), default=0)
    for c in everything:
        if c.old and c.new:
            print(f"  {c.name:<{width}}  {c.old}  ->  {c.new}")
        else:
            print(f"  {c.name:<{width}}  {'new' if c.new else 'removed'}")
    return 0


def _packages(tag: str) -> dict[str, str]:
    packages = registry.image(tag).packages
    if packages is None:
        raise CliError(f"the {_day(tag)} image has no package list, so it can't be compared")
    return packages


# ---------------------------------------------------------------- parser


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="drydock", description="A small update app for sleepy-arch")
    p.add_argument("--version", action="version", version=f"drydock {__version__}")
    sub = p.add_subparsers(dest="cmd", metavar="COMMAND")
    s = sub.add_parser("status", help="show the running image, updates and server builds")
    s.set_defaults(func=cmd_status)
    s = sub.add_parser("changes", help="show what's new in latest, or between two days")
    s.add_argument("days", nargs="*", metavar="DAY", help="OLD and NEW as YYYYMMDD")
    s.set_defaults(func=cmd_changes)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.cmd:
        parser.print_help()
        return 0
    try:
        return args.func(args)
    except (CliError, builds.BuildError, registry.RegistryError, system.StateError) as e:
        print(f"drydock: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
