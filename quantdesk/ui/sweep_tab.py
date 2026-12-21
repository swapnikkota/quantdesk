"""Parameter sweep tab: try a grid of settings, compare them on a heatmap, check them out-of-sample."""
from __future__ import annotations

import traceback

import numpy as np
from matplotlib import colormaps
from matplotlib.patches import Rectangle
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QHBoxLayout, QHeaderView, QLabel,
                               QMessageBox, QProgressBar, QPushButton, QSpinBox, QSplitter, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from quantdesk.core import FloatParam, IntParam, sweep
from quantdesk.core.sweep import Axis

from . import theme
from .widgets import ChartCanvas

NONE = "(none)"


class SweepWorker(QThread):
    progress = Signal(float, str)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, inp, axes, objective, holdout, parent=None):
        super().__init__(parent)
        self.inp, self.axes, self.objective, self.holdout = inp, axes, objective, holdout
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            res = sweep.run_sweep(
                self.inp["strategy_cls"], self.inp["params"], self.axes, self.inp["cfg"], self.inp["source"],
                self.objective, self.holdout, progress=self.progress.emit, cancelled=lambda: self._cancel)
            self.done.emit(res)
        except sweep.SweepCancelled:
            self.failed.emit("")
        except Exception as exc:
            self.failed.emit(f"{exc}\n\n{traceback.format_exc()}")


class AxisPicker(QWidget):
    """Choose a numeric strategy parameter and the range of values to try."""
    changed = Signal()

    def __init__(self, label: str, optional: bool, parent=None):
        super().__init__(parent)
        self.params: dict[str, object] = {}
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(QLabel(label))
        self.combo = QComboBox()
        self.combo.setMinimumWidth(190)
        self.optional = optional
        h.addWidget(self.combo)
        h.addWidget(QLabel("from"))
        self.lo = QDoubleSpinBox()
        self.hi = QDoubleSpinBox()
        for w in (self.lo, self.hi):
            w.setDecimals(4)
            w.setRange(-1e9, 1e9)
            w.setMaximumWidth(110)
        h.addWidget(self.lo)
        h.addWidget(QLabel("to"))
        h.addWidget(self.hi)
        h.addWidget(QLabel("steps"))
        self.steps = QSpinBox()
        self.steps.setRange(2, 30)
        self.steps.setValue(5)
        h.addWidget(self.steps)
        h.addStretch(1)
        self.combo.currentTextChanged.connect(self._picked)
        for w in (self.lo, self.hi, self.steps):
            w.valueChanged.connect(lambda *_: self.changed.emit())

    def set_params(self, params: list):
        prev = self.combo.currentText()
        self.params = {p.name: p for p in params if isinstance(p, (IntParam, FloatParam))}
        self.combo.blockSignals(True)
        self.combo.clear()
        if self.optional:
            self.combo.addItem(NONE)
        for p in self.params.values():
            self.combo.addItem(p.display, p.name)
        i = self.combo.findText(prev)
        if i >= 0:
            self.combo.setCurrentIndex(i)
        elif not self.optional and self.combo.count():
            self.combo.setCurrentIndex(0)
        self.combo.blockSignals(False)
        self._picked()

    def current(self):
        name = self.combo.currentData()
        return self.params.get(name) if name else None

    def _picked(self, *_):
        p = self.current()
        for w in (self.lo, self.hi, self.steps):
            w.setEnabled(p is not None)
        if p is not None:
            d = float(p.default)
            lo = max(float(p.min), d * 0.5 if d > 0 else d * 1.5)
            hi = min(float(p.max), d * 1.5 if d > 0 else d * 0.5)
            if isinstance(p, IntParam):
                lo, hi = round(lo), max(round(hi), round(lo) + 1)
                self.lo.setDecimals(0)
                self.hi.setDecimals(0)
            else:
                self.lo.setDecimals(max(2, min(4, p.decimals)))
                self.hi.setDecimals(max(2, min(4, p.decimals)))
            self.lo.setValue(lo)
            self.hi.setValue(hi)
        self.changed.emit()

    def axis(self) -> Axis | None:
        p = self.current()
        if p is None:
            return None
        return Axis(p.name, sweep.axis_values(p, self.lo.value(), self.hi.value(), self.steps.value()))

    def count(self) -> int:
        try:
            a = self.axis()
        except ValueError:
            return 0
        return len(a.values) if a else 1


def _heat(fig_ax, table, ax_names, col, title, best=None, fmt="{:.2f}"):
    """Draw a heatmap of one result column over two parameters (or a line for one)."""
    ax = fig_ax
    ax.set_title(title, loc="left", color=theme.TEXT, fontsize=10, fontweight="bold")
    if len(ax_names) == 1:
        t = table.sort_values(ax_names[0])
        ax.plot(t[ax_names[0]], t[col], color=theme.ACCENT, marker="o", lw=1.6)
        if best is not None:
            ax.axvline(best[ax_names[0]], color=theme.OPTION, lw=1, ls="--")
        ax.set_xlabel(ax_names[0])
        return
    piv = table.pivot(index=ax_names[1], columns=ax_names[0], values=col).sort_index().sort_index(axis=1)
    data = piv.values.astype(float)
    finite = data[np.isfinite(data)]
    lim = np.abs(finite).max() if finite.size else 1.0
    cmap = colormaps["RdYlGn"].with_extremes(bad=theme.RAISED)
    im = ax.imshow(np.ma.masked_invalid(data), origin="lower", aspect="auto", cmap=cmap, vmin=-lim, vmax=lim)
    ax.set_xticks(range(len(piv.columns)), [f"{c:g}" for c in piv.columns])
    ax.set_yticks(range(len(piv.index)), [f"{r:g}" for r in piv.index])
    ax.set_xlabel(ax_names[0])
    ax.set_ylabel(ax_names[1])
    ax.grid(False)
    for (r, c), v in np.ndenumerate(data):
        if np.isfinite(v):
            ax.text(c, r, fmt.format(v), ha="center", va="center", fontsize=8, color="#111")
    if best is not None:
        try:
            c = list(piv.columns).index(best[ax_names[0]])
            r = list(piv.index).index(best[ax_names[1]])
            ax.add_patch(Rectangle((c - 0.5, r - 0.5), 1, 1, fill=False, ec=theme.TEXT, lw=2))
        except ValueError:
            pass
    return im



def draw_sweep(fig, res):
    names = [a.name for a in res.axes]
    best = res.table.iloc[0] if len(res.table) else None
    cols = [res.objective] + ([res.oos_col] if res.has_holdout else [])
    titles = [f"{res.objective} (in-sample)" if res.has_holdout else res.objective,
              f"{res.objective} (out-of-sample, from {res.split_date})"]
    axs = fig.subplots(1, len(cols))
    axs = np.atleast_1d(axs)
    for ax, col, title in zip(axs, cols, titles):
        _heat(ax, res.table, names, col, title, best)
    fig.subplots_adjust(left=0.07, right=0.98, top=0.9, bottom=0.14, wspace=0.18)


class SweepTab(QWidget):
    def __init__(self, win, parent=None):
        super().__init__(parent)
        self.win = win
        self.worker: SweepWorker | None = None
        self.result = None
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 10, 10, 10)

        intro = QLabel("Try a range of settings for the strategy selected on the left and see which work "
                       "best. Everything else (symbols, dates, costs) comes from the left panel.")
        intro.setObjectName("muted")
        intro.setWordWrap(True)
        v.addWidget(intro)

        self.axis1 = AxisPicker("Sweep", False)
        self.axis2 = AxisPicker("and", True)
        v.addWidget(self.axis1)
        v.addWidget(self.axis2)

        row = QHBoxLayout()
        row.addWidget(QLabel("Score by"))
        self.objective = QComboBox()
        self.objective.addItems(sweep.OBJECTIVES)
        row.addWidget(self.objective)
        self.holdout = QCheckBox("Check on unseen data: hold out the last")
        self.holdout.setChecked(True)
        self.holdout.setToolTip("Settings are ranked on the earlier data, then re-tested on the held-out "
                                "end of the range. Guards against picking settings that only fit the past.")
        row.addWidget(self.holdout)
        self.holdout_pct = QSpinBox()
        self.holdout_pct.setRange(10, 60)
        self.holdout_pct.setValue(30)
        self.holdout_pct.setSuffix("%")
        row.addWidget(self.holdout_pct)
        row.addStretch(1)
        self.count_label = QLabel("")
        self.count_label.setObjectName("muted")
        row.addWidget(self.count_label)
        self.run_btn = QPushButton("Run sweep")
        self.run_btn.setObjectName("primary")
        self.run_btn.setMinimumWidth(130)
        self.run_btn.clicked.connect(self.run)
        row.addWidget(self.run_btn)
        v.addLayout(row)

        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        v.addWidget(self.bar)
        self.verdict = QLabel("")
        self.verdict.setWordWrap(True)
        v.addWidget(self.verdict)

        split = QSplitter(Qt.Vertical)
        self.canvas = ChartCanvas()
        self.canvas.setMinimumHeight(220)
        split.addWidget(self.canvas)
        bottom = QWidget()
        bv = QVBoxLayout(bottom)
        bv.setContentsMargins(0, 0, 0, 0)
        self.table = QTableWidget()
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        bv.addWidget(self.table)
        self.apply_btn = QPushButton("Use selected settings in the strategy panel")
        self.apply_btn.setEnabled(False)
        self.apply_btn.clicked.connect(self.apply_selected)
        bv.addWidget(self.apply_btn)
        split.addWidget(bottom)
        split.setSizes([360, 260])
        v.addWidget(split, 1)

        for a in (self.axis1, self.axis2):
            a.changed.connect(self._update_count)
        self.refresh()

    # --------------------------------------------------------------- inputs
    def refresh(self) -> None:
        """Called when the strategy changes: list its numeric parameters."""
        form = getattr(self.win, "strategy_form", None)
        params = [p for p in (form.params if form else []) if isinstance(p, (IntParam, FloatParam))]
        self.axis1.set_params(params)
        self.axis2.set_params(params)
        self.run_btn.setEnabled(bool(params))
        if not params:
            self.count_label.setText("This strategy has no numeric settings to sweep.")

    def _update_count(self) -> None:
        if not self.axis1.current():
            return
        n = self.axis1.count() * self.axis2.count()
        runs = n * (2 if self.holdout.isChecked() else 1)
        warn = f"  (limit {sweep.MAX_RUNS})" if n > sweep.MAX_RUNS else ""
        self.count_label.setText(f"{n} settings → {runs} backtests{warn}")

    # ----------------------------------------------------------------- run
    def run(self) -> None:
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.run_btn.setText("Stopping…")
            return
        a1, a2 = self.axis1.current(), self.axis2.current()
        if a1 is not None and a2 is not None and a1.name == a2.name:
            QMessageBox.warning(self, "Parameter sweep", "Choose two different parameters.")
            return
        try:
            axes = [a for a in (self.axis1.axis(), self.axis2.axis()) if a is not None]
        except ValueError as exc:
            QMessageBox.warning(self, "Parameter sweep", str(exc))
            return
        if not axes:
            return
        inp = self.win.collect_inputs()
        if inp is None:
            return
        self.win._save_state()
        holdout = self.holdout_pct.value() / 100 if self.holdout.isChecked() else 0.0
        self.worker = SweepWorker(inp, axes, self.objective.currentText(), holdout, self)
        self.worker.progress.connect(self._progress)
        self.worker.done.connect(self._done)
        self.worker.failed.connect(self._failed)
        self.run_btn.setText("Stop")
        self.verdict.setText("")
        self.bar.setValue(0)
        self.worker.start()

    def _progress(self, frac: float, msg: str) -> None:
        self.bar.setValue(int(frac * 1000))
        self.win.statusBar().showMessage(f"Sweep: {msg}")

    def _finish_ui(self) -> None:
        self.run_btn.setText("Run sweep")

    def _failed(self, msg: str) -> None:
        self._finish_ui()
        self.bar.setValue(0)
        if not msg:
            self.verdict.setText("Sweep stopped.")
            return
        first = msg.split("\n", 1)[0]
        self.verdict.setText(f"Sweep failed: {first}")
        self.win.log_view.appendPlainText(msg)
        QMessageBox.critical(self, "Parameter sweep", first)

    def _done(self, res) -> None:
        self._finish_ui()
        self.result = res
        self.bar.setValue(1000)
        self.canvas.draw_with(draw_sweep, res)
        self.verdict.setText(res.verdict())
        t = res.table
        names = [a.name for a in res.axes]
        cols = names + [c for c in t.columns if c not in names]
        self.table.clear()
        self.table.setColumnCount(len(cols))
        self.table.setRowCount(len(t))
        self.table.setHorizontalHeaderLabels(cols)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        for r in range(len(t)):
            for c, name in enumerate(cols):
                val = t.iloc[r][name]
                txt = "–" if isinstance(val, float) and not np.isfinite(val) else (
                    f"{val:g}" if name in names else f"{val:,.2f}")
                it = QTableWidgetItem(txt)
                it.setTextAlignment(Qt.AlignCenter)
                if r == 0:
                    it.setBackground(QColor(theme.ACCENT_DIM))
                self.table.setItem(r, c, it)
        if len(t):
            self.table.selectRow(0)
            self.apply_btn.setEnabled(True)
        n_err = len(res.errors)
        if n_err:
            self.verdict.setText(self.verdict.text() + f"  ({n_err} run(s) failed; see the Log tab.)")
            self.win.log_view.appendPlainText("Sweep errors:\n" + "\n".join(
                f"  {k}: {v}" for k, v in res.errors.items()))
        self.win.statusBar().showMessage("Sweep finished", 5000)

    def apply_selected(self) -> None:
        if self.result is None:
            return
        rows = self.table.selectionModel().selectedRows()
        r = rows[0].row() if rows else 0
        form = self.win.strategy_form
        for a in self.result.axes:
            ed = form.editors.get(a.name)
            val = self.result.table.iloc[r][a.name]
            if ed is not None:
                if hasattr(ed, "setValue"):
                    ed.setValue(float(val) if isinstance(ed, QDoubleSpinBox) else int(val))
        self.win.statusBar().showMessage("Settings copied to the strategy panel. Press Run backtest to see them.",
                                         8000)
