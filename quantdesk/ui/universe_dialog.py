"""Universe builder: top N stocks per sector, with filters, near-duplicate removal, import and export."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QGridLayout,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QProgressBar,
                               QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QTextEdit,
                               QVBoxLayout)

from quantdesk.core import universe as uni


class _Task(QThread):
    """Runs ``fn(progress, cancelled)`` off the UI thread. Errors are reported, never raised."""
    progress = Signal(str, int, int)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn, self._stop = fn, False

    def cancel(self):
        self._stop = True

    def run(self):
        try:
            self.done.emit(self.fn(self.progress.emit, lambda: self._stop))
        except Exception as exc:
            self.failed.emit(str(exc))


class UniverseDialog(QDialog):
    """After accept(), ``symbols_text`` holds what to put in the symbols box."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Stock universe — top N per sector")
        self.resize(760, 680)
        self.symbols_text = ""
        self.current: uni.Universe | None = None
        self.worker: _Task | None = None
        v = QVBoxLayout(self)
        v.addWidget(QLabel("Rank the S&P 500 inside each sector and keep the leaders. "
                           "Data is downloaded when you press Build."))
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

        # filters: 0 (or "off") switches a rule off
        d = uni.Filters()
        g = QGridLayout()
        g.addWidget(QLabel("Skip stocks priced below $"), 0, 0)
        self.min_price = self._spin(0, 1000, d.min_price, 0, "0 = off")
        g.addWidget(self.min_price, 0, 1)
        g.addWidget(QLabel("with average daily volume below $"), 0, 2)
        self.min_dv = self._spin(0, 5000, d.min_dollar_volume / 1e6, 0, "0 = off", suffix=" M")
        g.addWidget(self.min_dv, 0, 3)
        g.addWidget(QLabel("or less than"), 1, 0)
        self.min_years = self._spin(0, 40, d.min_years, 0, "0 = off", suffix=" years of history")
        g.addWidget(self.min_years, 1, 1)
        self.dedupe = QCheckBox("Drop near-duplicates: correlation of")
        self.dedupe.setChecked(True)
        self.dedupe.setToolTip("Daily-return correlation over the last 2 years. The larger company is kept "
                               "and the next-best stock in the sector takes the slot.")
        g.addWidget(self.dedupe, 1, 2)
        self.max_corr = self._spin(0.5, 0.99, d.max_corr, 2, "", step=0.01, suffix=" or more")
        g.addWidget(self.max_corr, 1, 3)
        v.addLayout(g)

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

        tools = QHBoxLayout()
        self.corr_btn = QPushButton("Check correlation…")
        self.corr_btn.setToolTip("List pairs in this universe that move almost identically")
        self.corr_btn.clicked.connect(self.check_correlation)
        self.corr_btn.setEnabled(False)
        self.import_btn = QPushButton("Import list…")
        self.import_btn.setToolTip("Load your own symbols from a CSV or text file")
        self.import_btn.clicked.connect(self.import_file)
        self.export_btn = QPushButton("Export CSV…")
        self.export_btn.clicked.connect(self.export_file)
        self.export_btn.setEnabled(False)
        for b in (self.corr_btn, self.import_btn, self.export_btn):
            tools.addWidget(b)
        tools.addStretch(1)
        v.addLayout(tools)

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

    @staticmethod
    def _spin(lo, hi, val, decimals, special, step=1.0, suffix=""):
        s = QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setDecimals(decimals)
        s.setSingleStep(step)
        s.setValue(val)
        s.setSuffix(suffix)
        s.setMinimumWidth(110)
        if special:
            s.setSpecialValueText("off")
        return s

    def filters(self) -> uni.Filters:
        return uni.Filters(min_price=self.min_price.value(), min_dollar_volume=self.min_dv.value() * 1e6,
                           min_years=self.min_years.value(),
                           max_corr=self.max_corr.value() if self.dedupe.isChecked() else 1.0)

    # ------------------------------------------------------------------ state
    def _rename(self, n: int):
        if self.name.text().startswith("sp500_top"):  # only touch the default name, never one the user typed
            self.name.setText(f"sp500_top{n}")

    def _refresh_saved(self):
        self.saved.clear()
        self.saved.addItems(uni.list_universes())
        self.load_btn.setEnabled(self.saved.count() > 0)

    def _show(self, u: uni.Universe, note: str = ""):
        self.current = u
        self.table.setRowCount(len(u.by_sector))
        for i, (sector, syms) in enumerate(u.by_sector.items()):
            self.table.setItem(i, 0, QTableWidgetItem(sector))
            self.table.setItem(i, 1, QTableWidgetItem(", ".join(syms)))
        for b in (self.save_btn, self.use_btn, self.corr_btn, self.export_btn):
            b.setEnabled(True)
        text = f"{len(u.symbols)} symbols in {len(u.by_sector)} groups."
        if u.rejected:
            text += f" {u.rejected} stocks failed the price, volume or history rules."
        if u.removed:
            ex = ", ".join(f"{a} (like {b}, {c:.2f})" for a, b, c in u.removed[:4])
            text += f" Dropped {len(u.removed)} near-duplicates: {ex}{'…' if len(u.removed) > 4 else ''}."
        self.status.setText(text + (" " + note if note else ""))

    def _start(self, fn, on_done, label):
        if self.worker and self.worker.isRunning():
            return
        self.worker = _Task(fn, self)
        self.worker.progress.connect(self._progress)
        self.worker.done.connect(on_done)
        self.worker.failed.connect(lambda m: self.status.setText(f"Failed: {m}"))
        self.worker.finished.connect(self._finished)
        self.bar.setVisible(True)
        self.bar.setRange(0, 0)
        self.build_btn.setText("Cancel")
        self.status.setText(label)
        self.worker.start()

    # ---------------------------------------------------------------- actions
    def build(self):
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            return
        n, metric, f = self.top_n.value(), self.metric_combo.currentData(), self.filters()
        self._start(lambda progress, cancelled: uni.build_pipeline(n, metric, f, progress=progress, cancelled=cancelled),
                    self._show, "Starting…")

    def _progress(self, stage: str, done: int, total: int):
        self.bar.setRange(0, total)
        self.bar.setValue(done)
        self.status.setText(f"{stage}…" + (f" {done} of {total}" if total else ""))

    def _finished(self):
        self.bar.setVisible(False)
        self.build_btn.setText("Build")

    def check_correlation(self):
        if not self.current:
            return
        syms, thr = self.current.symbols, self.max_corr.value()

        def work(progress, cancelled):
            progress("Measuring correlations", 0, 0)
            return uni.correlated_pairs(uni.fetch_returns(syms, 2.0), thr)

        self._start(work, lambda pairs: self._show_pairs(pairs, thr), "Measuring correlations…")

    def _show_pairs(self, pairs, thr):
        self.status.setText(f"{len(pairs)} pairs at {thr:.2f} or more.")
        box = QDialog(self)
        box.setWindowTitle("Correlation check")
        box.resize(420, 380)
        lay = QVBoxLayout(box)
        lay.addWidget(QLabel(f"Pairs with daily-return correlation of {thr:.2f} or more (last 2 years):"))
        te = QTextEdit()
        te.setReadOnly(True)
        te.setPlainText("\n".join(f"{a:8s} {b:8s} {c:.2f}" for a, b, c in pairs) or "None. No near-duplicates found.")
        lay.addWidget(te)
        close = QPushButton("Close")
        close.clicked.connect(box.accept)
        lay.addWidget(close)
        box.exec()

    def import_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import symbols", str(Path.home()),
                                              "Symbol lists (*.csv *.txt);;All files (*)")
        if not path:
            return
        try:
            u = uni.parse_symbol_file(Path(path).read_text(encoding="utf-8-sig"), Path(path).stem)
        except (OSError, UnicodeDecodeError, uni.UniverseError) as exc:
            QMessageBox.warning(self, "QuantDesk", f"Could not import {Path(path).name}: {exc}")
            return
        safe = "".join(ch if ch.isalnum() or ch in "_.-" else "_" for ch in Path(path).stem)[:60]
        self.name.setText(safe or "imported")
        self._show(u, "Imported. Press Save to keep it, or Check correlation to look for near-duplicates.")

    def export_file(self):
        if not self.current:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export CSV", str(Path.home() / f"{self.name.text() or 'universe'}.csv"),
                                              "CSV (*.csv)")
        if path:
            try:
                Path(path).write_text(uni.universe_to_csv(self.current), encoding="utf-8")
                self.status.setText(f"Exported to {path}")
            except OSError as exc:
                QMessageBox.warning(self, "QuantDesk", f"Could not write the file: {exc}")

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
        if u.top_n:
            self.top_n.setValue(u.top_n)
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
