"""Main window: the running image, what a newer one changes, and the buttons that act on it."""

from __future__ import annotations

import re
import time
from datetime import datetime

from PySide6.QtCore import QObject, QProcess, QRunnable, Qt, QThreadPool, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont, QKeySequence, QTextCursor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from drydock import builds, changes, local, news, registry, system
from drydock.progress import Progress

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
BUILD_STATES = {"waiting": "not run today"}


def local_time(when: datetime) -> str:
    when = when.astimezone()
    return f"{when.day} {MONTHS[when.month - 1]} {when:%H:%M}"


def day_name(tag: str) -> str:
    """20261202 -> 2 Dec. Other tags stay as they are."""
    try:
        day = datetime.strptime(tag, "%Y%m%d")
    except ValueError:
        return tag
    return f"{day.day} {MONTHS[day.month - 1]}"


def warn(parent: QWidget, text: str) -> None:
    box = QMessageBox(QMessageBox.Warning, "drydock", text, QMessageBox.Ok, parent)
    box.setTextFormat(Qt.PlainText)  # errors can contain <...>
    box.exec()


def confirm(parent: QWidget, title: str, text: str) -> bool:
    return QMessageBox.question(parent, title, text) == QMessageBox.Yes


# ---------------------------------------------------------------- background reading


class _Task(QRunnable):
    def __init__(self, signal, fn, done):
        super().__init__()
        self.signal, self.fn, self.done = signal, fn, done

    def run(self):
        result, error = None, ""
        try:
            result = self.fn()
        except Exception as e:  # one broken part must not take the rest down
            error = str(e) or type(e).__name__
        try:
            self.signal.emit(self.done, result, error)
        except RuntimeError:  # the window is gone
            pass


class Background(QObject):
    """Runs functions in other threads. done(result, error) is called in the window's thread."""

    finished = Signal(object, object, str)

    def __init__(self, parent: QObject):
        super().__init__(parent)
        self.finished.connect(self._deliver)

    def run(self, fn, done) -> None:
        QThreadPool.globalInstance().start(_Task(self.finished, fn, done))

    def _deliver(self, done, result, error: str) -> None:
        done(result, error)


# ---------------------------------------------------------------- widgets


class PlainLabel(QLabel):
    """Never shows rich text: errors and news come from outside."""

    def __init__(self, text: str = ""):
        super().__init__(text)
        self.setTextFormat(Qt.PlainText)
        self.setWordWrap(True)


class LogView(QPlainTextEdit):
    def __init__(self):
        super().__init__()
        self.setReadOnly(True)
        self.setMaximumBlockCount(5000)
        mono = QFont("monospace")
        mono.setStyleHint(QFont.Monospace)
        self.setFont(mono)

    def add(self, text: str) -> None:
        text = ANSI.sub("", text).replace("\r\n", "\n").replace("\r", "\n")
        self.moveCursor(QTextCursor.End)
        self.insertPlainText(text)
        self.moveCursor(QTextCursor.End)

    def follow(self, process: QProcess) -> None:
        process.setProcessChannelMode(QProcess.MergedChannels)
        process.readyReadStandardOutput.connect(
            lambda: self.add(bytes(process.readAllStandardOutput()).decode(errors="replace"))
        )


class ChangesView(QWidget):
    """A line of text (counts or a message), and the changed packages below it."""

    def __init__(self):
        super().__init__()
        self.label = PlainLabel()
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(2)
        self.tree.setColumnWidth(0, 220)
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.NoSelection)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.label)
        layout.addWidget(self.tree, 1)
        layout.addStretch()
        self.show_message("")

    def show_message(self, text: str) -> None:
        self.label.setText(text)
        self.label.setVisible(bool(text))
        self.tree.clear()
        self.tree.hide()

    def show_changes(self, c: changes.Changes, title: str = "") -> None:
        self.show_message(
            f"{title}{len(c.updated)} updated, {len(c.added)} added, {len(c.removed)} removed"
        )
        rows = [(x.name, f"{x.old}  →  {x.new}") for x in c.updated]
        rows += [(x.name, f"new  {x.new}") for x in c.added]
        rows += [(x.name, "removed") for x in c.removed]
        self.tree.addTopLevelItems([QTreeWidgetItem(row) for row in rows])
        self.tree.setVisible(bool(rows))


class DaysDialog(QDialog):
    """Compare two days, or pick one to go back to (`chosen` after it's accepted)."""

    def __init__(self, background: Background, can_switch: bool, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Register")
        self.resize(560, 520)
        self.background, self.can_switch = background, can_switch
        self.chosen: str | None = None

        self.label = PlainLabel("Loading…")
        self.days = QListWidget()
        self.days.setSelectionMode(QAbstractItemView.MultiSelection)
        self.days.itemSelectionChanged.connect(self._selection_changed)
        self.changes = ChangesView()
        self.btn_compare = QPushButton("Compare")
        self.btn_compare.clicked.connect(self.compare)
        self.btn_switch = QPushButton("Go back to this day")
        self.btn_switch.clicked.connect(self.choose)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)

        row = QHBoxLayout()
        row.addWidget(self.btn_compare)
        row.addWidget(self.btn_switch)
        row.addStretch()
        row.addWidget(close)
        layout = QVBoxLayout(self)
        layout.addWidget(self.label)
        layout.addWidget(self.days, 1)
        layout.addWidget(self.changes, 2)
        layout.addLayout(row)

        self._selection_changed()
        background.run(registry.days, self._days_loaded)

    def selected(self) -> list[str]:
        """Oldest first."""
        return sorted(item.data(Qt.UserRole) for item in self.days.selectedItems())

    def _days_loaded(self, days, error: str) -> None:
        if error:
            self.label.setText(error)
            return
        self.label.setText("Pick one day to go back to, or two to compare.")
        for tag in days:
            item = QListWidgetItem(day_name(tag))
            item.setData(Qt.UserRole, tag)
            self.days.addItem(item)

    def _selection_changed(self) -> None:
        count = len(self.selected())
        self.btn_compare.setEnabled(count == 2)
        self.btn_switch.setEnabled(count == 1 and self.can_switch)
        self.changes.show_message("")

    def compare(self) -> None:
        tags = self.selected()

        def done(images, error: str) -> None:
            if self.selected() != tags:
                return
            if error:
                self.changes.show_message(error)
                return
            missing = [day_name(i.tag) for i in images if i.packages is None]
            if missing:
                self.changes.show_message(
                    f"Can't compare: no package list for {' and '.join(missing)}. "
                    "You can still go back to a day without one."
                )
                return
            old, new = images
            self.changes.show_changes(
                changes.compare(old.packages, new.packages),
                f"{day_name(old.tag)}  →  {day_name(new.tag)}:  ",
            )

        self.changes.show_message("Comparing…")
        self.background.run(lambda: [registry.image(tag) for tag in tags], done)

    def choose(self) -> None:
        tag = self.selected()[0]
        if confirm(
            self, "Go back",
            f"Go back to the image from {day_name(tag)}?\n\n"
            "This PC then stays on that day until you press Switch to latest.",
        ):
            self.chosen = tag
            self.accept()


class BuildLogDialog(QDialog):
    """Follows a server build. Closing it stops only the log, not the build."""

    def __init__(self, name: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(f"Building {name}")
        self.resize(760, 480)
        self.log = LogView()
        layout = QVBoxLayout(self)
        layout.addWidget(PlainLabel("Closing this window doesn't stop the build."))
        layout.addWidget(self.log)
        self.process = QProcess(self)
        self.log.follow(self.process)
        self.process.finished.connect(lambda *_: self.log.add("\nThe log has ended.\n"))
        self.process.errorOccurred.connect(
            lambda _: self.log.add(f"\nCan't follow the log: {self.process.errorString()}\n")
        )
        self.finished.connect(self.stop)
        program, *args = builds.log_command(name)
        self.process.start(program, args)

    def stop(self) -> None:
        self.process.blockSignals(True)
        if self.process.state() != QProcess.NotRunning:
            self.process.terminate()
            if not self.process.waitForFinished(1000):
                self.process.kill()
                self.process.waitForFinished(1000)


# ---------------------------------------------------------------- window


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("drydock")
        self.resize(800, 600)
        self.background = Background(self)
        self.generation = 0  # results from before the last refresh are dropped
        self.closed = False
        self.running: system.Running | None = None
        self.state_error = ""
        self.pending = False
        self.rolled_back = False  # a queued rollback can't be read from the system
        self.waiting: str | None = None  # digest of the image that starts after the restart
        self.image: registry.Image | None = None  # that image, otherwise latest
        self.image_error = ""
        self.builds_known = False
        self.job: QProcess | None = None
        self.job_title = ""
        self.job_bootc = True  # its output and exit code are bootc's and pkexec's
        self.vm: QProcess | None = None  # the test VM, which runs next to other commands
        self.build_log: BuildLogDialog | None = None
        self.disk_flavor: str | None = None  # of the disk image Disk made, while drydock is open

        self.heading = PlainLabel()
        f = self.heading.font()
        f.setPointSizeF(f.pointSizeF() * 1.5)
        f.setBold(True)
        self.heading.setFont(f)
        self.detail = PlainLabel()
        self.changes = ChangesView()

        self.news_label = PlainLabel()
        self.news = QListWidget()  # draws its items as plain text
        self.news.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)  # long titles end in …
        self.news.itemClicked.connect(self.open_news)
        self.news_label.hide()
        self.news.hide()

        self.btn_main = QPushButton("Update")
        self.btn_main.clicked.connect(self.main_action)
        self.btn_rollback = QPushButton("Roll back")
        self.btn_rollback.clicked.connect(self.roll_back)
        self.btn_days = QPushButton("Register")
        self.btn_days.clicked.connect(self.other_days)

        # the image on this PC, in the flavor picked here
        self.flavor = QComboBox()
        self.flavor.addItems(local.flavors())
        self.flavor.setToolTip("Flavor for the buttons on the right")
        self.btn_pbuild = QPushButton("Pbuild")
        self.btn_pbuild.setToolTip("Build, rechunk and push the image on this PC")
        self.btn_pbuild.clicked.connect(self.build_and_push)
        self.btn_local_build = QPushButton("Build")
        self.btn_local_build.setToolTip("Build and rechunk the image on this PC")
        self.btn_local_build.clicked.connect(self.local_build)
        self.btn_push = QPushButton("Push")
        self.btn_push.setToolTip("Push the image built on this PC to the registry")
        self.btn_push.clicked.connect(self.push)
        self.btn_disk = QPushButton("Disk")
        self.btn_disk.setToolTip("Make a disk image for the test VM")
        self.btn_disk.clicked.connect(self.make_disk)
        self.btn_vm = QPushButton("Run-vm")
        self.btn_vm.setToolTip("Start the disk image in the test VM")
        self.btn_vm.clicked.connect(self.run_vm)
        self.disk_dot = QLabel("●")
        buttons = QHBoxLayout()
        for b in (
            self.btn_main, self.btn_rollback, self.btn_days,
            self.btn_pbuild, self.btn_local_build, self.btn_push, self.btn_disk, self.btn_vm,
        ):
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)  # together they fill the row
            if b is self.btn_pbuild:
                buttons.addWidget(self.flavor)
            buttons.addWidget(b)
        buttons.addWidget(self.disk_dot)
        # without the image repo on this PC, only the buttons for the running system are shown
        has_repo = local.available()
        for w in (self.flavor, self.btn_pbuild, self.btn_local_build, self.btn_push, self.btn_disk, self.btn_vm, self.disk_dot):
            w.setVisible(has_repo)

        self.builds_label = PlainLabel("Server builds:  loading…")
        self.btn_build = QPushButton("Build")
        menu = QMenu(self.btn_build)
        for name in builds.NAMES:
            menu.addAction(name, lambda n=name: self.build(n))
        self.btn_build.setMenu(menu)
        builds_row = QHBoxLayout()
        builds_row.addWidget(self.builds_label, 1)
        builds_row.addWidget(self.btn_build)

        self.log = LogView()
        self.log.hide()  # until the first command runs
        self.progress: Progress | None = None  # while a download runs
        self.partial = b""  # an unfinished line of the command's output
        self.progress_label = PlainLabel()
        self.progress_bar = QProgressBar()
        self.progress_label.hide()
        self.progress_bar.hide()

        top = QWidget()
        layout = QVBoxLayout(top)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.heading)
        layout.addWidget(self.detail)
        layout.addWidget(self.changes, 2)
        layout.addWidget(self.news_label)
        layout.addWidget(self.news)
        layout.addLayout(buttons)
        layout.addLayout(builds_row)
        layout.addWidget(self.progress_label)
        layout.addWidget(self.progress_bar)
        # the log below a handle that can be dragged up, to see more of a command's output
        self.splitter = QSplitter(Qt.Vertical)
        self.splitter.addWidget(top)
        self.splitter.addWidget(self.log)
        self.splitter.setStretchFactor(0, 2)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setChildrenCollapsible(False)
        central = QWidget()
        QVBoxLayout(central).addWidget(self.splitter)
        self.setCentralWidget(central)

        app_menu = self.menuBar().addMenu("&drydock")
        app_menu.addAction("Refresh", QKeySequence("F5"), self.refresh)
        self.act_clean = app_menu.addAction("Clean up podman", self.clean)
        self.act_delete_disk = app_menu.addAction("Delete disk image", self.delete_disk)
        self.act_clean.setVisible(has_repo)
        self.act_delete_disk.setVisible(has_repo)
        app_menu.addAction("Quit", QKeySequence("Ctrl+Q"), self.close)
        self.refresh()

    # ------------------------------------------------------------ reading

    def refresh(self) -> None:
        self.generation += 1
        self.running, self.state_error, self.pending = None, "", False
        try:  # only small local files, so not in the background
            self.running = system.running()
            self.pending = system.restart_pending()
        except system.StateError as e:
            self.state_error = str(e)
        self.waiting = system.waiting_digest() if self.pending else None
        self.image, self.image_error = None, ""
        self.changes.show_message("")
        self._update()

        tag = self.waiting or "latest"
        self._load(lambda: registry.image(tag), self._image_loaded)
        self._load(builds.status, self._builds_loaded)
        if self.running:
            built = self.running.built
            self._load(lambda: news.since(built), self._news_loaded)

    def _load(self, fn, show) -> None:
        generation = self.generation

        def done(result, error: str) -> None:
            if generation == self.generation:
                show(result, error)

        self.background.run(fn, done)

    def _image_loaded(self, image, error: str) -> None:
        self.image, self.image_error = image, error
        self._update()
        if error:
            self.changes.show_message(error)
        elif not self._differs() or self.rolled_back:
            pass
        elif image.packages is None:
            self.changes.show_message("The new image has no package list, so its changes can't be shown.")
        else:
            self._load(lambda: changes.compare(system.installed(), image.packages), self._changes_loaded)

    def _changes_loaded(self, result, error: str) -> None:
        if error:
            self.changes.show_message(error)
        else:
            self.changes.show_changes(result)

    def _news_loaded(self, items, error: str) -> None:
        self.news.clear()
        for n in items or []:
            item = QListWidgetItem(" ".join(n.title.split()))
            item.setData(Qt.UserRole, n.link)
            item.setForeground(self.palette().link())
            self.news.addItem(item)
        row = max(self.news.sizeHintForRow(0), 0)
        self.news.setFixedHeight(min(self.news.count(), 4) * row + 2 * self.news.frameWidth())
        self.news.setVisible(bool(items))
        if error:
            self.news_label.setText(f"Arch news:  {error}")
        else:
            self.news_label.setText("Arch news since your image:" + ("" if items else "  none"))
        self.news_label.show()

    def _builds_loaded(self, result, error: str) -> None:
        self.builds_known = not error
        text = error or "   ".join(f"{b.name} {BUILD_STATES.get(b.state, b.state)}" for b in result)
        self.builds_label.setText(f"Server builds:  {text}")
        self._update()

    # ------------------------------------------------------------ state

    def _differs(self) -> bool:
        return bool(self.running and self.image and not self.running.same_as(self.image))

    def _waiting(self) -> bool:
        return self.pending or self.rolled_back

    def _heading(self) -> str:
        if self.running is None:
            return "Can't read this PC's image"
        if self._waiting():
            return "Restart waiting"
        if not self.running.tracks_latest:
            return f"Not tracking latest: this PC stays on {day_name(self.running.tag)}"
        if self.image_error:
            return "Can't check for updates"
        if self.image is None:
            return "Checking for updates…"
        return "Update ready" if self._differs() else "Up to date"

    def _detail(self) -> str:
        if self.running is None:
            return self.state_error
        text = f"Running  {local_time(self.running.built)}"
        if self.rolled_back:
            return f"{text}   →   After restart  the previous image"
        if self._differs():
            if self.waiting:
                what = "After restart"
            else:
                what = "New" if self.running.tracks_latest and not self.pending else "Latest"
            text += f"   →   {what}  {local_time(self.image.built)}"
        return text

    def _update(self) -> None:
        self.heading.setText(self._heading())
        self.detail.setText(self._detail())
        idle = self.job is None
        known = self.running is not None
        if self._waiting():
            text, useful = "Restart", True
        elif known and not self.running.tracks_latest:
            text, useful = "Switch to latest", True
        else:
            text, useful = "Update", self.image is None or self._differs()
        self.btn_main.setText(text)
        self.btn_main.setEnabled(idle and known and useful)
        # a second rollback would undo the first
        self.btn_rollback.setEnabled(idle and known and not self.rolled_back)
        self.btn_days.setEnabled(idle)
        self.btn_build.setEnabled(idle and self.builds_known)

        disk = local.disk_time()
        self.disk_dot.setStyleSheet(f"color: {'#27ae60' if disk else '#da4453'}")
        which = f" ({self.disk_flavor})" if self.disk_flavor else ""
        self.disk_dot.setToolTip(f"Disk image{which} from {local_time(disk)}" if disk else "No disk image")
        self.flavor.setEnabled(idle)
        self.btn_pbuild.setEnabled(idle)
        self.btn_local_build.setEnabled(idle)
        self.act_clean.setEnabled(idle)
        self.act_delete_disk.setEnabled(idle and bool(disk) and self.vm is None)
        self.btn_push.setEnabled(idle)
        self.btn_disk.setEnabled(idle and self.vm is None)
        disk_busy = not idle and self.job_title in ("Disk", "Delete disk image")
        self.btn_vm.setEnabled(bool(disk) and self.vm is None and not disk_busy)

    # ------------------------------------------------------------ commands

    def run_command(
        self, title: str, command: list[str], on_success=None, tag: str = "", bootc: bool = True
    ) -> None:
        """Run a command and show its output in the log. `tag` is the image it downloads, if any."""
        if self.job is not None:
            return
        p = QProcess(self)
        p.setProcessChannelMode(QProcess.MergedChannels)
        p.readyReadStandardOutput.connect(lambda: self._output(bytes(p.readAllStandardOutput())))
        self.partial = b""
        if tag:
            self._start_progress(tag)
        p.finished.connect(
            lambda code, status: self._job_finished(code if status == QProcess.NormalExit else -1, on_success)
        )
        p.errorOccurred.connect(
            lambda err: self._job_finished(None, on_success) if err == QProcess.FailedToStart else None
        )
        self.job, self.job_title, self.job_bootc = p, title, bootc
        self.log.show()
        self.log.add(f"{title}…\n")
        self._update()
        program, *args = command
        p.start(program, args)

    def _start_progress(self, tag: str) -> None:
        progress = self.progress = Progress()

        def done(image, _error: str) -> None:
            if image:  # otherwise the bar only shows that it's working
                progress.layers = image.layers

        self.background.run(lambda: registry.image(tag), done)
        self._show_progress()

    def _show_progress(self) -> None:
        percent = self.progress.percent
        self.progress_bar.setRange(0, 0 if percent is None else 100)
        self.progress_bar.setValue(percent or 0)
        self.progress_label.setText(self.progress.text)
        self.progress_label.show()
        self.progress_bar.show()

    def _output(self, data: bytes) -> None:
        *lines, self.partial = (self.partial + data).split(b"\n")
        for line in lines:
            text = line.decode(errors="replace")
            if self.progress and self.progress.feed(text, time.monotonic()):
                self._show_progress()
            else:
                self.log.add(text + "\n")

    def _job_finished(self, code: int | None, on_success) -> None:
        if self.partial:
            self._output(b"\n")
        self.progress = None
        self.progress_label.hide()
        self.progress_bar.hide()
        title, error = self.job_title, self.job.errorString()
        output = self.log.toPlainText().rpartition(f"{title}…\n")[2] if self.job_bootc else ""
        # bootc doesn't download an image the PC already has
        previous = "existing Some(Rollback)" in output or ("No changes in" in output and self._differs())
        self.job.deleteLater()
        self.job = None
        if previous:
            message = f"{title}: this PC already has that image as its previous one. Press Roll back to return to it."
        elif "existing Some(Booted)" in output:
            message = f"{title}: this PC already runs that image. Switching works when there's a newer one."
        elif "Next boot: current deployment" in output:
            self.rolled_back = False
            message = f"{title}: a rollback was already waiting, and is now undone. Press Roll back again to redo it."
        elif code == 0:
            message = f"{title}: done"
            if on_success:
                on_success()
        elif code is None:
            message = f"{title} couldn't start: {error}"
        elif self.job_bootc and code in (126, 127):  # pkexec
            message = f"{title} was cancelled: no permission was given at the password prompt."
        else:
            message = f"{title} failed (exit code {code}). The log shows why."
        self.log.add(f"{message}\n\n")
        self.refresh()
        if message != f"{title}: done":
            warn(self, message)

    def main_action(self) -> None:
        if self._waiting():
            if confirm(self, "Restart", "Restart the PC now?"):
                self.run_command("Restart", system.restart_command())
        elif not self.running.tracks_latest:
            self.switch("latest")
        else:
            self.run_command("Update", system.upgrade_command(), self._staged, "latest")

    def switch(self, tag: str) -> None:
        self.run_command(f"Switch to {day_name(tag)}", system.switch_command(tag), self._staged, tag)

    def _staged(self) -> None:
        self.rolled_back = False  # bootc starts the new image instead

    def roll_back(self) -> None:
        if confirm(
            self, "Roll back",
            "Go back to the previous image at the next restart?\n\n"
            "This also discards an update that waits for a restart.",
        ):
            self.run_command("Roll back", system.rollback_command(), self._rolled_back)

    def _rolled_back(self) -> None:
        self.rolled_back = True

    def other_days(self) -> None:
        d = DaysDialog(self.background, self.running is not None, self)
        if d.exec() and d.chosen:
            self.switch(d.chosen)

    # ------------------------------------------------------------ the image on this PC

    def _new_latest(self, flavor: str) -> str:
        if flavor == "kde":
            return "It becomes the new latest."
        return "It's a separate image: this PC doesn't update from it."

    def local_build(self) -> None:
        self.run_command("Build", local.build_command(self.flavor.currentText()), bootc=False)

    def build_and_push(self) -> None:
        flavor = self.flavor.currentText()
        if confirm(
            self, "Pbuild",
            f"Build the {flavor} image on this PC and push it to the registry?\n\n{self._new_latest(flavor)}",
        ):
            self.run_command("Pbuild", local.build_push_command(flavor), bootc=False)

    def push(self) -> None:
        flavor = self.flavor.currentText()
        if confirm(
            self, "Push",
            f"Push the {flavor} image built on this PC to the registry?\n\n{self._new_latest(flavor)}",
        ):
            self.run_command("Push", local.push_command(flavor), bootc=False)

    def make_disk(self) -> None:
        flavor, disk = self.flavor.currentText(), local.disk_time()
        if not disk or confirm(
            self, "Disk",
            f"Replace the disk image from {local_time(disk)} with one of the {flavor} image?\n\n"
            "Everything in the test VM is lost.",
        ):
            self.disk_flavor = None  # the old disk is deleted first
            self.run_command(
                "Disk", local.disk_command(flavor), lambda: setattr(self, "disk_flavor", flavor), bootc=False
            )

    def delete_disk(self) -> None:
        if confirm(self, "Delete disk image", "Delete the disk image?\n\nEverything in the test VM is lost."):
            self.disk_flavor = None
            self.run_command("Delete disk image", local.delete_disk_command(), bootc=False)

    def clean(self) -> None:
        if confirm(
            self, "Clean up podman",
            "Delete unnamed images older than a day, and leftover build containers?\n\n"
            "Don't do this while a build runs in a terminal: it would break.",
        ):
            self.run_command("Clean up podman", local.clean_command(), bootc=False)

    def run_vm(self) -> None:
        p = self.vm = QProcess(self)
        self.log.follow(p)
        p.finished.connect(lambda code, status: self._vm_finished(code if status == QProcess.NormalExit else -1))
        p.errorOccurred.connect(lambda err: self._vm_finished(None) if err == QProcess.FailedToStart else None)
        self.log.show()
        self.log.add("Run-vm…\n")
        self._update()
        program, *args = local.vm_command()
        p.start(program, args)

    def _vm_finished(self, code: int | None) -> None:
        error = self.vm.errorString()
        self.vm.deleteLater()
        self.vm = None
        ended = code in (0, 143)  # systemd-vmspawn is terminated (143) when the VM shuts down
        if ended:
            message = "Run-vm: done"
        elif code is None:
            message = f"Run-vm couldn't start: {error}"
        else:
            message = f"Run-vm failed (exit code {code}). The log shows why."
        self.log.add(f"{message}\n\n")
        self._update()
        if not ended:
            warn(self, message)

    # ------------------------------------------------------------ news and builds

    def open_news(self, item: QListWidgetItem) -> None:
        url = QUrl(item.data(Qt.UserRole))
        if url.scheme() in ("http", "https"):
            QDesktopServices.openUrl(url)

    def build(self, name: str) -> None:
        if not confirm(
            self, "Build",
            f"Build the {name} image on the server?\n\nThis pushes a new image to the registry.",
        ):
            return

        def done(_result, error: str) -> None:
            if self.closed:
                return
            if error:
                warn(self, error)
                return
            if self.build_log:
                self.build_log.close()
            self.build_log = BuildLogDialog(name, self)
            self.build_log.show()
            self._load(builds.status, self._builds_loaded)

        self.background.run(lambda: builds.start(name), done)

    # ------------------------------------------------------------ closing

    def closeEvent(self, event) -> None:
        if self.job is not None and self.job_title != "Restart":
            event.ignore()
            QMessageBox.information(self, "drydock", f"{self.job_title} is still running. Wait until it's done.")
            return
        if self.vm is not None and self.job_title != "Restart":
            event.ignore()
            QMessageBox.information(self, "drydock", "The test VM is still running. Shut it down first.")
            return
        self.closed = True
        self.generation += 1
        if self.build_log:
            self.build_log.close()
        event.accept()
