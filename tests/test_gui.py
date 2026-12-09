import os
import sys
import time
from datetime import datetime, timezone

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import QProcess, Qt, QThreadPool  # noqa: E402

from drydock import builds, changes, local, news, registry, system  # noqa: E402
from drydock.gui import window as win  # noqa: E402

OLD = {"linux": "7.3.5-1", "mesa": "26.1.0-1", "nano": "9.0-1"}
NEW = {"linux": "7.3.6-1", "mesa": "26.2.0-1", "gamescope": "3.20-1"}
DIFF = changes.Changes(
    updated=[changes.Change("linux", "7.3.5-1", "7.3.6-1"), changes.Change("mesa", "26.1.0-1", "26.2.0-1")],
    added=[changes.Change("gamescope", None, "3.20-1")],
    removed=[changes.Change("nano", "9.0-1", None)],
)
SLEEP = [sys.executable, "-c", "import time; time.sleep(30)"]


def when(day, hour=15):
    return datetime(2026, 12, day, hour, 5, tzinfo=timezone.utc)


class Fake:
    """What the core functions return. Exceptions are raised instead."""

    def __init__(self):
        self.running = system.Running(when(3), "latest", "sha256:old")
        self.pending = False
        self.waiting = None
        self.images = {
            "latest": registry.Image("latest", "sha256:new", when(4), NEW),
            "20261203": registry.Image("20261203", "sha256:old", when(3), OLD),
            "20261202": registry.Image("20261202", "sha256:older", when(2), None),
        }
        self.days = ["20261204", "20261203", "20261202"]
        self.news = [news.Item("<b>linux</b> & mesa need manual steps", "https://archlinux.org/news/1", when(4))]
        self.builds = [builds.Build(n, "ok", when(4), when(4)) for n in builds.NAMES]
        self.started = []
        self.command = ["true"]
        self.log_command = ["true"]
        self.calls = []  # arguments of the local commands, e.g. ("template",)
        self.disk = None


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def core(monkeypatch):
    fake = Fake()

    def give(value):
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(system, "running", lambda: give(fake.running))
    monkeypatch.setattr(system, "restart_pending", lambda: fake.pending)
    monkeypatch.setattr(system, "waiting_digest", lambda: fake.waiting)
    monkeypatch.setattr(system, "installed", lambda: OLD)
    monkeypatch.setattr(system, "upgrade_command", lambda: [*fake.command])
    monkeypatch.setattr(system, "switch_command", lambda tag: [*fake.command])
    monkeypatch.setattr(system, "rollback_command", lambda: [*fake.command])
    monkeypatch.setattr(system, "restart_command", lambda: [*fake.command])
    for name in ("build", "build_push", "push", "disk", "delete_disk", "clean", "vm"):
        monkeypatch.setattr(local, f"{name}_command", lambda *args: fake.calls.append(args) or [*fake.command])
    monkeypatch.setattr(local, "flavors", lambda: ["kde", "template"])
    monkeypatch.setattr(local, "available", lambda: True)
    monkeypatch.setattr(local, "disk_time", lambda: fake.disk)
    monkeypatch.setattr(registry, "image", lambda tag="latest": give(fake.images[tag]))
    monkeypatch.setattr(registry, "days", lambda: give(fake.days))
    monkeypatch.setattr(changes, "compare", lambda old, new: DIFF)
    monkeypatch.setattr(news, "since", lambda t: give(fake.news))
    monkeypatch.setattr(builds, "status", lambda: give(fake.builds))
    monkeypatch.setattr(builds, "start", fake.started.append)
    monkeypatch.setattr(builds, "log_command", lambda name: [*fake.log_command])
    return fake


@pytest.fixture(autouse=True)
def popups(monkeypatch):
    """Modal message boxes would block forever offscreen. Record them and answer Yes."""
    shown = []
    monkeypatch.setattr(win, "warn", lambda parent, text: shown.append(text))
    monkeypatch.setattr(win, "confirm", lambda parent, title, text: shown.append(title) or True)
    monkeypatch.setattr(QtWidgets.QMessageBox, "information", lambda *a: shown.append(a[2]))
    return shown


def settle(app, until=lambda: True):
    """Wait for background reads, the reads they start, and `until`."""
    end = time.monotonic() + 10
    while time.monotonic() < end:
        done = until()  # before the reads: a command that ends starts new ones
        for _ in range(3):
            QThreadPool.globalInstance().waitForDone(5000)
            app.processEvents()
        if done and until():
            return
        time.sleep(0.01)
    raise AssertionError("timed out")


@pytest.fixture
def open_window(app, core):
    windows = []

    def make():
        w = win.MainWindow()
        windows.append(w)
        w.show()
        settle(app)
        return w

    yield make
    for w in windows:
        if w.job:
            w.job.kill()
            settle(app, lambda: w.job is None)
        if w.vm:
            w.vm.kill()
            settle(app, lambda: w.vm is None)
        w.close()
    settle(app)


def run(app, w, button):
    button.click()
    settle(app, lambda: w.job is None)


def rows(view):
    items = [view.tree.topLevelItem(i) for i in range(view.tree.topLevelItemCount())]
    return [(i.text(0), i.text(1)) for i in items]


def test_update_ready(open_window):
    w = open_window()
    assert w.heading.text() == "Update ready"
    assert f"Running  {win.local_time(when(3))}" in w.detail.text()
    assert f"New  {win.local_time(when(4))}" in w.detail.text()
    assert w.btn_main.text() == "Update" and w.btn_main.isEnabled()
    assert w.changes.label.text() == "2 updated, 1 added, 1 removed"
    assert rows(w.changes) == [
        ("linux", "7.3.5-1  →  7.3.6-1"), ("mesa", "26.1.0-1  →  26.2.0-1"),
        ("gamescope", "new  3.20-1"), ("nano", "removed"),
    ]
    assert w.builds_label.text() == "Server builds:  b-a-kde ok   b-a-gnome ok   b-a-niri ok   f-kde ok   f-gnome ok"


def test_local_time(monkeypatch):
    monkeypatch.setenv("TZ", "UTC-1")
    time.tzset()
    try:
        assert win.local_time(when(3)) == "3 Dec 16:05"
    finally:
        monkeypatch.undo()
        time.tzset()


def test_up_to_date(open_window, core):
    core.running = system.Running(when(4), "latest", "sha256:new")
    w = open_window()
    assert w.heading.text() == "Up to date"
    assert not w.btn_main.isEnabled() and w.btn_rollback.isEnabled()


def test_not_tracking_latest(open_window, core):
    core.running = system.Running(when(2), "20261202", "sha256:older")
    w = open_window()
    assert w.heading.text() == "Not tracking latest: this PC stays on 2 Dec"
    assert w.btn_main.text() == "Switch to latest" and w.btn_main.isEnabled()


def test_restart_waiting_still_shows_the_changes(open_window, core):
    core.pending = True
    w = open_window()
    assert w.heading.text() == "Restart waiting" and w.btn_main.text() == "Restart"
    assert "3 Dec" in w.detail.text() and "4 Dec" in w.detail.text()
    assert len(rows(w.changes)) == 4


def test_reopened_window_shows_the_waiting_image(open_window, core):
    core.pending, core.waiting = True, "sha256:older"
    core.images["sha256:older"] = core.images["20261202"]
    w = open_window()
    assert f"After restart  {win.local_time(when(2))}" in w.detail.text()


def test_same_image_pushed_again_is_no_update(open_window, core):
    core.running = system.Running(when(4), "latest", "sha256:other")
    assert open_window().heading.text() == "Up to date"


def test_no_package_list(open_window, core):
    core.images["latest"] = registry.Image("latest", "sha256:new", when(4), None)
    w = open_window()
    assert w.heading.text() == "Update ready" and w.btn_main.isEnabled()
    assert "no package list" in w.changes.label.text() and not rows(w.changes)


def test_one_broken_part_leaves_the_rest(open_window, core):
    core.images["latest"] = registry.RegistryError("Can't reach the registry")
    w = open_window()
    assert w.heading.text() == "Can't check for updates"
    assert w.changes.label.text() == "Can't reach the registry"
    assert "ok" in w.builds_label.text() and w.news.count() == 1

    core.images["latest"] = registry.Image("latest", "sha256:new", when(4), NEW)
    core.news = news.NewsError("No news")
    core.builds = builds.BuildError("Can't reach the server")
    w = open_window()
    assert w.heading.text() == "Update ready" and len(rows(w.changes)) == 4
    assert "No news" in w.news_label.text()
    assert "Can't reach the server" in w.builds_label.text() and not w.btn_build.isEnabled()


def test_not_a_bootc_system(open_window, core):
    core.running = system.StateError("Not a bootc system")
    w = open_window()
    assert w.detail.text() == "Not a bootc system"
    assert not w.btn_main.isEnabled() and not w.btn_rollback.isEnabled()


def test_update_then_restart(app, open_window, core, monkeypatch, popups):
    w = open_window()
    monkeypatch.setattr(core, "command", ["echo", "pulled the image"])
    w.btn_main.click()
    assert not any(b.isEnabled() for b in (w.btn_main, w.btn_rollback, w.btn_days, w.btn_build))
    core.pending, core.waiting = True, "latest"  # bootc has staged the update
    settle(app, lambda: w.job is None)
    assert "pulled the image" in w.log.toPlainText() and "Update: done" in w.log.toPlainText()
    assert w.btn_main.text() == "Restart" and "After restart" in w.detail.text()
    run(app, w, w.btn_main)
    assert popups == ["Restart"]  # asked first


def test_rollback_is_remembered(app, open_window, popups):
    w = open_window()
    run(app, w, w.btn_rollback)
    assert popups == ["Roll back"]
    assert w.heading.text() == "Restart waiting" and w.btn_main.text() == "Restart"
    assert "the previous image" in w.detail.text()
    assert not w.btn_rollback.isEnabled()


@pytest.mark.parametrize("code, text", [(1, "failed (exit code 1)"), (126, "cancelled"), (127, "cancelled")])
def test_failed_command(app, open_window, core, popups, code, text):
    core.command = ["sh", "-c", f"exit {code}"]
    w = open_window()
    run(app, w, w.btn_rollback)
    assert text in popups[-1] and text in w.log.toPlainText()
    assert w.heading.text() == "Update ready"  # nothing was queued


# What bootc 1.17 prints
@pytest.mark.parametrize("output, code, text", [
    ("Target image has the same fs-verity digest as the existing Some(Rollback) deployment.", 1, "Press Roll back"),
    ("No changes in: 192.168.1.10:5000/bootc-arch-kde:latest", 0, "Press Roll back"),
    ("Target image has the same fs-verity digest as the existing Some(Booted) deployment.", 1, "already runs"),
])
def test_image_is_already_on_the_pc(app, open_window, core, popups, output, code, text):
    core.command = ["sh", "-c", f"echo '{output}'; exit {code}"]
    w = open_window()
    run(app, w, w.btn_main)
    assert text in popups[-1] and w.heading.text() == "Update ready"


def test_second_rollback_undoes_the_first(app, open_window, core, popups):
    core.command = ["echo", "Next boot: current deployment"]  # queued before this window opened
    w = open_window()
    run(app, w, w.btn_rollback)
    assert "undone" in popups[-1] and w.heading.text() == "Update ready"


def test_missing_program(app, open_window, core, popups):
    core.command = ["/no/such/program"]
    w = open_window()
    run(app, w, w.btn_main)
    assert "couldn't start" in popups[-1] and w.btn_main.isEnabled()


def test_window_stays_open_while_a_command_runs(app, open_window, core, popups):
    core.command = SLEEP
    w = open_window()
    w.btn_main.click()
    assert not w.close() and w.isVisible()
    assert "still running" in popups[-1]
    w.job.kill()
    settle(app, lambda: w.job is None)
    assert "failed" in popups[-1]
    assert w.close()


def test_news_is_plain_text_and_opens_only_web_links(open_window, core, monkeypatch):
    core.news.append(news.Item("bad", "file:///etc/passwd", when(4)))
    opened = []
    monkeypatch.setattr(win.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    w = open_window()
    assert w.news.item(0).text() == "<b>linux</b> & mesa need manual steps"
    for i in range(2):
        w.open_news(w.news.item(i))
    assert opened == ["https://archlinux.org/news/1"]


def select(d, *tags):
    for i in range(d.days.count()):
        d.days.item(i).setSelected(d.days.item(i).data(Qt.UserRole) in tags)


def test_other_days(app, open_window, core):
    core.images["20261204"] = registry.Image("20261204", "sha256:new", when(4), NEW)
    w = open_window()
    d = win.DaysDialog(w.background, True, w)
    settle(app)
    assert [d.days.item(i).text() for i in range(3)] == ["4 Dec", "3 Dec", "2 Dec"]
    assert not d.btn_compare.isEnabled() and not d.btn_switch.isEnabled()

    select(d, "20261204", "20261203")
    d.compare()
    settle(app)
    assert d.changes.label.text() == "3 Dec  →  4 Dec:  2 updated, 1 added, 1 removed"

    select(d, "20261203", "20261202")
    d.compare()
    settle(app)
    assert "no package list for 2 Dec" in d.changes.label.text() and not rows(d.changes)

    select(d, "20261202")
    assert not d.btn_compare.isEnabled()
    d.btn_switch.click()
    assert d.chosen == "20261202"


def test_build_follows_the_log_until_closed(app, open_window, core, popups):
    core.log_command = SLEEP
    w = open_window()
    w.build("f-kde")
    settle(app, lambda: w.build_log is not None)
    assert popups == ["Build"] and core.started == ["f-kde"]
    first = w.build_log.process
    assert first.state() != QProcess.NotRunning
    w.build_log.reject()
    assert first.state() == QProcess.NotRunning

    w.build("b-a-kde")
    settle(app, lambda: w.build_log.process is not first)
    assert w.close()  # a log doesn't keep the window open
    assert w.build_log.process.state() == QProcess.NotRunning


def test_build_refused(app, open_window, monkeypatch, popups):
    def refuse(name):
        raise builds.BuildError("b-a-kde is already building")

    monkeypatch.setattr(builds, "start", refuse)
    w = open_window()
    w.build("b-a-kde")
    settle(app)
    assert popups[-1] == "b-a-kde is already building" and w.build_log is None


def test_progress_bar(app, open_window, core):
    event = '{"type":"ProgressBytes","steps":0,"stepsCached":1,"subtasks":[{"id":"a","bytes":5,"bytesTotal":10}]}'
    core.images["latest"] = registry.Image("latest", "sha256:new", when(4), NEW, layers={"a": 10, "old": 90})
    core.command = ["sh", "-c", f"echo text; echo drydock-on-pc: oci-layer-old; sleep 0.3; echo '{event}'; printf 'last line'; sleep 1"]
    w = open_window()
    w.btn_main.click()
    settle(app, lambda: w.progress_bar.value() == 50)
    assert w.progress_bar.isVisible() and "0 of 1 new layers" in w.progress_label.text()
    settle(app, lambda: w.job is None)
    assert not w.progress_bar.isVisible()
    log = w.log.toPlainText()
    assert "text\n" in log and "last line\n" in log and "ProgressBytes" not in log


def test_many_changes_can_be_scrolled(app, open_window, core, monkeypatch):
    many = [changes.Change(f"package{i}", None, "1-1") for i in range(500)]
    monkeypatch.setattr(changes, "compare", lambda old, new: changes.Changes([], many, []))
    w = open_window()
    assert w.changes.tree.topLevelItemCount() == 500 and w.changes.tree.verticalScrollBar().maximum() > 400


def test_local_build_and_push(app, open_window, core, popups):
    core.command = ["echo", "No changes in: x"]  # only bootc's own output has a special meaning
    w = open_window()
    run(app, w, w.btn_local_build)
    assert popups == [] and "Build: done" in w.log.toPlainText()
    run(app, w, w.btn_push)
    assert popups == ["Push"] and "Push: done" in w.log.toPlainText()
    core.command = ["sh", "-c", "exit 127"]
    run(app, w, w.btn_local_build)
    assert "Build failed (exit code 127)" in popups[-1]


def test_flavor(app, open_window, core, popups):
    w = open_window()
    assert w.flavor.currentText() == "kde"
    run(app, w, w.btn_local_build)
    w.flavor.setCurrentText("template")
    run(app, w, w.btn_push)
    w.btn_disk.click()
    assert not w.flavor.isEnabled()
    core.disk = when(4)
    settle(app, lambda: w.job is None)
    assert core.calls == [("kde",), ("template",), ("template",)]
    assert w.flavor.isEnabled() and "(template)" in w.disk_dot.toolTip()


def test_disk(app, open_window, core, popups):
    w = open_window()
    assert w.disk_dot.toolTip() == "No disk image" and not w.btn_vm.isEnabled()
    w.btn_disk.click()
    core.disk = when(4)
    settle(app, lambda: w.job is None)
    assert popups == []  # nothing to replace
    assert "4 Dec" in w.disk_dot.toolTip() and w.btn_vm.isEnabled()
    run(app, w, w.btn_disk)
    assert popups == ["Disk"]


def test_pbuild_and_menu(app, open_window, core, popups):
    core.disk = when(4)
    w = open_window()
    for name, start in (
        ("Pbuild", w.btn_pbuild.click), ("Clean up podman", w.act_clean.trigger),
        ("Delete disk image", w.act_delete_disk.trigger),
    ):
        start()
        settle(app, lambda: w.job is None)
        assert popups[-1] == name and f"{name}: done" in w.log.toPlainText()
    core.disk = None
    w.refresh()
    assert not w.act_delete_disk.isEnabled()


def test_no_local_buttons_without_the_repo(app, open_window, core, monkeypatch):
    monkeypatch.setattr(local, "available", lambda: False)
    w = open_window()
    assert not w.btn_pbuild.isVisible() and not w.flavor.isVisible() and not w.disk_dot.isVisible()
    assert not w.act_clean.isVisible() and not w.act_delete_disk.isVisible()
    assert w.btn_main.isVisible() and w.btn_build.isVisible()


def test_log_can_be_dragged_up(app, open_window, core):
    w = open_window()
    w.log.show()
    app.processEvents()
    log_height = w.splitter.sizes()[1]
    w.splitter.moveSplitter(0, 1)  # as far up as it goes
    assert w.splitter.sizes()[1] > log_height and w.btn_main.isVisible()


def test_vm_runs_next_to_other_commands(app, open_window, core, popups):
    core.disk, core.command = when(4), SLEEP
    w = open_window()
    w.btn_vm.click()
    assert not w.btn_vm.isEnabled() and not w.btn_disk.isEnabled()
    assert w.btn_main.isEnabled() and w.btn_local_build.isEnabled()
    assert not w.close() and "still running" in popups[-1]
    w.vm.kill()
    settle(app, lambda: w.vm is None)
    assert "Run-vm failed" in popups[-1] and w.btn_vm.isEnabled()


def test_vm_shut_down(app, open_window, core, popups):
    core.disk, core.command = when(4), ["sh", "-c", "exit 143"]
    w = open_window()
    w.btn_vm.click()
    settle(app, lambda: w.vm is None)
    assert popups == [] and "Run-vm: done" in w.log.toPlainText()


def test_vm_cant_start(app, open_window, core, popups):
    core.disk, core.command = when(4), ["/no/such/program"]
    w = open_window()
    w.btn_vm.click()
    settle(app, lambda: w.vm is None)
    assert "couldn't start" in popups[-1]
