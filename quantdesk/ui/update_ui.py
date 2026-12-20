"""Update check / download / install flow for the desktop app."""
from __future__ import annotations

from PySide6.QtCore import QObject, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QMessageBox,
                               QProgressDialog, QPushButton, QTextBrowser, QVBoxLayout)

from quantdesk import __version__, updater
from quantdesk.core import config


class _Check(QThread):
    result = Signal(object)
    failed = Signal(str)

    def run(self):
        try:
            self.result.emit(updater.check())
        except Exception as exc:
            self.failed.emit(str(exc))


class _Download(QThread):
    progress = Signal(float)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, info, parent=None):
        super().__init__(parent)
        self.info = info

    def run(self):
        try:
            self.done.emit(updater.download(self.info, self.progress.emit))
        except Exception as exc:
            self.failed.emit(str(exc))


class UpdateDialog(QDialog):
    UPDATE, LATER, SKIP = 1, 2, 3

    def __init__(self, info: updater.UpdateInfo, can_install: bool, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Update available")
        self.resize(560, 420)
        self.choice = self.LATER
        v = QVBoxLayout(self)
        head = QLabel(f"<b>QuantDesk {info.version}</b> is available. You have {__version__}.")
        head.setObjectName("h1")
        v.addWidget(head)
        notes = QTextBrowser()
        notes.setOpenExternalLinks(True)
        notes.setMarkdown(info.notes or "_No release notes._")
        v.addWidget(notes, 1)
        row = QHBoxLayout()
        skip = QPushButton("Skip this version")
        skip.clicked.connect(lambda: self._done(self.SKIP))
        row.addWidget(skip)
        row.addStretch(1)
        later = QPushButton("Later")
        later.clicked.connect(lambda: self._done(self.LATER))
        row.addWidget(later)
        go = QPushButton("Update and restart" if can_install else "Open download page")
        go.setObjectName("primary")
        go.setDefault(True)
        go.clicked.connect(lambda: self._done(self.UPDATE))
        row.addWidget(go)
        v.addLayout(row)

    def _done(self, choice):
        self.choice = choice
        self.accept()


class UpdateController(QObject):
    """Owns the background threads so they outlive the menu action that started them."""

    def __init__(self, window):
        super().__init__(window)
        self.win = window
        self._threads = []
        updater.cleanup_old_downloads()

    @staticmethod
    def check_on_launch_enabled() -> bool:
        return bool(config.get("updates.check_on_launch", True))

    @staticmethod
    def set_check_on_launch(on: bool) -> None:
        config.set_many({"updates.check_on_launch": bool(on)})

    def check(self, manual: bool) -> None:
        t = _Check(self)
        t.result.connect(lambda info: self._checked(info, manual))
        t.failed.connect(lambda msg: self._check_failed(msg, manual))
        self._threads.append(t)
        if manual:
            self.win.statusBar().showMessage("Checking for updates…")
        t.start()

    def _check_failed(self, msg: str, manual: bool) -> None:
        if manual:
            QMessageBox.warning(self.win, "Check for updates", msg)
        self.win.statusBar().showMessage("Update check failed (offline?)", 5000)

    def _checked(self, info, manual: bool) -> None:
        if info is None:
            if manual:
                QMessageBox.information(self.win, "Check for updates",
                                        f"You're up to date (QuantDesk {__version__}).")
            return
        if not manual and config.get("updates.skip_version") == info.version:
            return
        kind = updater.install_kind()
        can_install = (kind == "bundle" and info.asset_url is not None) or (kind == "pip" and info.wheel_url)
        dlg = UpdateDialog(info, bool(can_install), self.win)
        dlg.exec()
        if dlg.choice == UpdateDialog.SKIP:
            config.set_many({"updates.skip_version": info.version})
        elif dlg.choice == UpdateDialog.UPDATE:
            if kind == "source":
                QMessageBox.information(
                    self.win, "Update from source",
                    "You're running QuantDesk from a source checkout. Update it with:\n\n"
                    "    git pull\n    pip install -e .\n\nthen restart the app.")
            elif not can_install:
                QDesktopServices.openUrl(QUrl(info.page_url))
            elif kind == "pip":
                self._install_pip(info)
            else:
                self._download(info)

    def _download(self, info) -> None:
        prog = QProgressDialog(f"Downloading QuantDesk {info.version}…", "Cancel", 0, 1000, self.win)
        prog.setWindowModality(Qt.WindowModal)
        prog.setMinimumDuration(0)
        prog.setValue(0)
        t = _Download(info, self)
        self._threads.append(t)
        t.progress.connect(lambda f: prog.setValue(int(f * 1000)))
        prog.canceled.connect(t.terminate)

        def done(path):
            prog.close()
            try:
                updater.apply_bundle_update(path)
            except Exception as exc:
                QMessageBox.critical(self.win, "Update failed", str(exc))
                return
            self.win.statusBar().showMessage("Restarting to finish the update…")
            QApplication.instance().quit()

        def failed(msg):
            prog.close()
            QMessageBox.critical(self.win, "Update failed", msg)

        t.done.connect(done)
        t.failed.connect(failed)
        t.start()

    def _install_pip(self, info) -> None:
        self.win.statusBar().showMessage(f"Installing QuantDesk {info.version}…")
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            updater.apply_pip_update(info)
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self.win, "Update failed", str(exc))
            return
        QApplication.restoreOverrideCursor()
        QApplication.instance().quit()
