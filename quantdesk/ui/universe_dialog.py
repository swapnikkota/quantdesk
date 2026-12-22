"""Universe builder: pick the top N stocks of every sector and use them as the symbol list."""
from __future__ import annotations

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMessageBox, QProgressBar, QPushButton, QSpinBox, QTableWidget,
                               QTableWidgetItem, QVBoxLayout)

from quantdesk.core import universe as uni


class _Build(QThread):
    progress = Signal(int, int)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, top_n: int, metric: str, parent=None):
        super().__init__(parent)
        self.top_n, self.metric_key, self._stop = top_n, metric, False

    def cancel(self):
        self._stop = True

    def run(self):
        try:
            cons = uni.fetch_constituents()
            scores = uni.fetch_scores([c["symbol"] for c in cons], self.metric_key,
                                      progress=self.progress.emit, cancelled=lambda: self._stop)
            self.done.emit(uni.build_universe(cons, scores, self.top_n, self.metric_key))
        except Exception as exc:  # shown to the user; never crash the app from a worker
            self.failed.emit(str(exc))


class UniverseDialog(QDialog):
    """After accept(), ``symbols_text`` holds what to put in the symbols box."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Stock universe — top N per sector")
        self.resize(720, 560)
        self.symbols_text = ""
        self.current: uni.Universe | None = None
        self.worker: _Build | None = None
        v = QVBoxLayout(self)
        v.addWidget(QLabel("Rank the S&P 500 inside each sector and keep the leaders. "
                           "The list is downloaded when you press Build."))
        row = QHBoxLayout()
        row.addWidget(QLabel("Keep top"))
        self.top_n = QSpinBox()
        self.top_n.setRange(1, 30)
        self.top_n.setValue(uni.DEFAULT_TOP_N)
        self.top_n.setMinimumWidth(64)
        self.top_n.valueChanged.connect(self._rename)
        row.addWidget(self.top_n)
        row.addWidget(QLabel("per sector, ranked by"))
        self.metric_combo = QComboBox()
        for k, label in uni.METRICS.items():
            self.metric_combo.addItem(label, k)
        row.addWidget(self.metric_combo, 1)
        self.build_btn = QPushButton("Build")
        self.build_btn.clicked.connect(self.build)
        row.addWidget(self.build_btn)
        v.addLayout(row)
        self.bar = QProgressBar()
        self.bar.setVisible(False)
        v.addWidget(self.bar)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        v.addWidget(self.status)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Sector", "Symbols (largest first)"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        v.addWidget(self.table, 1)
        save = QHBoxLayout()
        save.addWidget(QLabel("Save as"))
        self.name = QLineEdit("sp500_top7")
        save.addWidget(self.name, 1)
        self.save_btn = QPushButton("Save")
        self.save_btn.clicked.connect(self.save)
        self.save_btn.setEnabled(False)
        save.addWidget(self.save_btn)
        v.addLayout(save)
        load = QHBoxLayout()
        load.addWidget(QLabel("Saved universes"))
        self.saved = QComboBox()
        load.addWidget(self.saved, 1)
        self.load_btn = QPushButton("Load")
        self.load_btn.clicked.connect(self.load)
        load.addWidget(self.load_btn)
        v.addLayout(load)
        self._refresh_saved()
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        self.use_btn = QPushButton("Use these symbols")
        self.use_btn.setObjectName("primary")
        self.use_btn.setEnabled(False)
        self.use_btn.clicked.connect(self.use)
        cancel = QPushButton("Close")
        cancel.clicked.connect(self.reject)
        bottom.addWidget(cancel)
        bottom.addWidget(self.use_btn)
        v.addLayout(bottom)

    # ------------------------------------------------------------------ state
    def _rename(self, n: int):
        if self.name.text().startswith("sp500_top"):  # only touch the default name, never one the user typed
            self.name.setText(f"sp500_top{n}")

    def _refresh_saved(self):
        self.saved.clear()
        self.saved.addItems(uni.list_universes())
        self.load_btn.setEnabled(self.saved.count() > 0)

    def _show(self, u: uni.Universe):
        self.current = u
        self.table.setRowCount(len(u.by_sector))
        for i, (sector, syms) in enumerate(u.by_sector.items()):
            self.table.setItem(i, 0, QTableWidgetItem(sector))
            self.table.setItem(i, 1, QTableWidgetItem(", ".join(syms)))
        self.save_btn.setEnabled(True)
        self.use_btn.setEnabled(True)
        self.status.setText(f"{len(u.symbols)} symbols in {len(u.by_sector)} sectors.")

    # ---------------------------------------------------------------- actions
    def build(self):
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            return
        self.worker = _Build(self.top_n.value(), self.metric_combo.currentData(), self)
        self.worker.progress.connect(self._progress)
        self.worker.done.connect(self._built)
        self.worker.failed.connect(self._failed)
        self.worker.finished.connect(self._finished)
        self.bar.setVisible(True)
        self.bar.setRange(0, 0)
        self.build_btn.setText("Cancel")
        self.status.setText("Downloading the S&P 500 list and ranking it…")
        self.worker.start()

    def _progress(self, done: int, total: int):
        self.bar.setRange(0, total)
        self.bar.setValue(done)
        self.status.setText(f"Ranking… {done} of {total}")

    def _built(self, u):
        self._show(u)

    def _failed(self, msg: str):
        self.status.setText(f"Could not build the list: {msg}")

    def _finished(self):
        self.bar.setVisible(False)
        self.build_btn.setText("Build")

    def save(self):
        if not self.current:
            return
        try:
            path = uni.save_universe(self.name.text(), self.current)
        except uni.UniverseError as exc:
            QMessageBox.warning(self, "QuantDesk", str(exc))
            return
        self._refresh_saved()
        self.saved.setCurrentText(self.name.text().strip())
        self.status.setText(f"Saved. Type @{self.name.text().strip()} in the symbols box to reuse it. ({path})")

    def load(self):
        try:
            u = uni.load_universe(self.saved.currentText())
        except uni.UniverseError as exc:
            QMessageBox.warning(self, "QuantDesk", str(exc))
            return
        self.top_n.setValue(max(1, u.top_n))
        self.name.setText(u.name)
        self._show(u)

    def use(self):
        if self.current:
            self.symbols_text = ", ".join(self.current.symbols)
            self.accept()

    def done(self, code):
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(3000)
        super().done(code)
