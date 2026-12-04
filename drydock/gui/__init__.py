"""PySide6 GUI. It only calls the core functions and runs the commands they return."""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        print("drydock: the GUI needs PySide6 (pacman -S pyside6)", file=sys.stderr)
        return 1
    from PySide6.QtCore import QThreadPool
    from PySide6.QtGui import QIcon

    from drydock.gui.window import MainWindow

    app = QApplication.instance() or QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("drydock")
    app.setDesktopFileName("drydock")
    app.setWindowIcon(QIcon.fromTheme("drydock", QIcon.fromTheme("system-software-update")))
    w = MainWindow()
    w.show()
    code = app.exec()
    # Python must not shut down while a background read still runs
    QThreadPool.globalInstance().clear()
    QThreadPool.globalInstance().waitForDone()
    return code
