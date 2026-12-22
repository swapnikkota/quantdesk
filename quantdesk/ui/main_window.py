"""QuantDesk main window."""
from __future__ import annotations

import os
import traceback
from datetime import date
from pathlib import Path

from PySide6.QtCore import QDate, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDateEdit, QDialog,
                               QDialogButtonBox, QFileDialog, QGroupBox, QHBoxLayout, QHeaderView,
                               QInputDialog, QLabel, QLineEdit, QMainWindow, QMessageBox,
                               QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSplitter,
                               QTableView, QTabWidget, QTextBrowser, QVBoxLayout, QWidget)

from quantdesk import __version__
from quantdesk.core import REGISTRY, BacktestConfig, config, run_backtest, universe
from quantdesk.core.data import INTERVALS
from quantdesk.core.params import SecretParam
from quantdesk.core.settings import BACKTEST_PARAMS, OPTION_MODEL_PARAMS

from . import charts, theme
from .sweep_tab import SweepTab
from .universe_dialog import UniverseDialog
from .update_ui import UpdateController
from .widgets import CardGrid, ChartCanvas, DataFrameModel, ParamForm

CARDS = ["Total return %", "CAGR %", "Sharpe", "Max drawdown %",
         "Benchmark return %", "Win rate %", "Closed trades", "Final equity"]


class BacktestWorker(QThread):
    progress = Signal(float)
    message = Signal(str)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, strategy, source, cfg, parent=None):
        super().__init__(parent)
        self.strategy, self.source, self.cfg = strategy, source, cfg

    def run(self):
        try:
            res = run_backtest(self.strategy, self.source, self.cfg,
                               progress=self.progress.emit, log=self.message.emit)
            self.done.emit(res)
        except Exception as exc:
            self.failed.emit(f"{exc}\n\n{traceback.format_exc()}")


def _section(title: str) -> tuple[QGroupBox, QVBoxLayout]:
    box = QGroupBox(title)
    lay = QVBoxLayout(box)
    lay.setSpacing(6)
    return box, lay


def _muted(text: str = "") -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("muted")
    lab.setWordWrap(True)
    return lab


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"QuantDesk {__version__}")
        self.resize(1440, 900)
        self.results = []
        self.worker: BacktestWorker | None = None
        self.panels = []
        self.state = config.get("ui", {}) or {}
        self.updates = UpdateController(self)
        self._build_menu()
        self._build_ui()
        self._restore()
        self.statusBar().showMessage(self._plugin_summary())
        if UpdateController.check_on_launch_enabled() and not os.environ.get("QUANTDESK_NO_UPDATE_CHECK"):
            QTimer.singleShot(2000, lambda: self.updates.check(manual=False))

    # ------------------------------------------------------------------ layout
    def _build_menu(self) -> None:
        mb = self.menuBar()
        m = mb.addMenu("&File")
        a = QAction("Export results…", self, shortcut=QKeySequence("Ctrl+E"), triggered=self.export_results)
        m.addAction(a)
        m.addAction(QAction("Save chart image…", self, triggered=self.save_chart))
        m.addSeparator()
        m.addAction(QAction("Quit", self, shortcut=QKeySequence.Quit, triggered=self.close))

        m = mb.addMenu("&Run")
        m.addAction(QAction("Run backtest", self, shortcut=QKeySequence("Ctrl+R"), triggered=self.run))

        m = mb.addMenu("&Plugins")
        m.addAction(QAction("Reload plugins", self, shortcut=QKeySequence("Ctrl+Shift+R"),
                            triggered=self.reload_plugins))
        m.addAction(QAction("Open plugins folder", self, triggered=self.open_plugins_folder))
        m.addAction(QAction("New strategy from template…", self, triggered=self.new_strategy_template))
        m.addAction(QAction("Loaded plugins…", self, triggered=self.show_plugins))

        m = mb.addMenu("&Help")
        m.addAction(QAction("Check for updates…", self, triggered=lambda: self.updates.check(manual=True)))
        auto = QAction("Check for updates on launch", self, checkable=True)
        auto.setChecked(UpdateController.check_on_launch_enabled())
        auto.toggled.connect(UpdateController.set_check_on_launch)
        m.addAction(auto)
        m.addSeparator()
        m.addAction(QAction("About QuantDesk", self, triggered=self.about))

    def _build_ui(self) -> None:
        split = QSplitter(Qt.Horizontal)
        split.setHandleWidth(1)
        self.setCentralWidget(split)

        # ---- left: configuration
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(12, 12, 8, 12)
        lv.setSpacing(4)

        box, lay = _section("Market data")
        self.source_combo = QComboBox()
        lay.addWidget(self.source_combo)
        self.source_desc = _muted()
        lay.addWidget(self.source_desc)
        self.source_form_holder = QVBoxLayout()
        lay.addLayout(self.source_form_holder)
        self.source_form: ParamForm | None = None
        lay.addWidget(QLabel("Symbols"))
        self.symbols = QLineEdit("SPY")
        self.symbols.setPlaceholderText("e.g. SPY, QQQ, AAPL  or  @my_universe")
        self.symbols.setToolTip("Comma separated. @name expands to a saved universe (Universe… button).")
        srow = QHBoxLayout()
        srow.addWidget(self.symbols, 1)
        self.universe_btn = QPushButton("Universe…")
        self.universe_btn.setToolTip("Build or load a list of the top stocks in each sector")
        self.universe_btn.clicked.connect(self.open_universe)
        srow.addWidget(self.universe_btn)
        lay.addLayout(srow)
        row = QHBoxLayout()
        self.start = QDateEdit(QDate(2019, 1, 1))
        self.end = QDateEdit(QDate.currentDate().addDays(-1))
        for d in (self.start, self.end):
            d.setCalendarPopup(True)
            d.setDisplayFormat("yyyy-MM-dd")
        row.addWidget(QLabel("From"))
        row.addWidget(self.start, 1)
        row.addWidget(QLabel("To"))
        row.addWidget(self.end, 1)
        lay.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel("Bar size"))
        self.interval = QComboBox()
        self.interval.addItems(INTERVALS)
        row.addWidget(self.interval, 1)
        self.use_cache = QCheckBox("Use cache")
        self.use_cache.setChecked(True)
        row.addWidget(self.use_cache)
        lay.addLayout(row)
        lv.addWidget(box)

        box, lay = _section("Strategy")
        row = QHBoxLayout()
        self.category_combo = QComboBox()
        row.addWidget(self.category_combo)
        self.strategy_combo = QComboBox()
        row.addWidget(self.strategy_combo, 1)
        lay.addLayout(row)
        self.strategy_desc = _muted()
        lay.addWidget(self.strategy_desc)
        self.strategy_form_holder = QVBoxLayout()
        lay.addLayout(self.strategy_form_holder)
        self.strategy_form: ParamForm | None = None
        lv.addWidget(box)

        box, lay = _section("Backtest settings")
        self.bt_form = ParamForm(BACKTEST_PARAMS, self.state.get("backtest", {}))
        lay.addWidget(self.bt_form)
        lv.addWidget(box)

        box, lay = _section("Options pricing model")
        self.opt_form = ParamForm(OPTION_MODEL_PARAMS, self.state.get("options", {}))
        lay.addWidget(self.opt_form)
        lv.addWidget(box)
        lv.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(left)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        left_outer = QWidget()
        lo = QVBoxLayout(left_outer)
        lo.setContentsMargins(0, 0, 0, 0)
        lo.setSpacing(0)
        lo.addWidget(scroll, 1)
        foot = QWidget()
        fv = QVBoxLayout(foot)
        fv.setContentsMargins(12, 8, 16, 12)
        self.run_btn = QPushButton("Run backtest")
        self.run_btn.setObjectName("primary")
        self.run_btn.clicked.connect(self.run)
        fv.addWidget(self.run_btn)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.progress.setRange(0, 1000)
        fv.addWidget(self.progress)
        lo.addWidget(foot)
        left_outer.setMinimumWidth(360)
        left_outer.setMaximumWidth(520)
        split.addWidget(left_outer)

        # ---- right: results
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(8, 12, 12, 12)
        head = QHBoxLayout()
        self.title = QLabel("No results yet")
        self.title.setObjectName("h1")
        head.addWidget(self.title, 1)
        head.addWidget(_muted("Run"))
        self.run_combo = QComboBox()
        self.run_combo.setMinimumWidth(320)
        self.run_combo.currentIndexChanged.connect(self._show_run)
        head.addWidget(self.run_combo)
        exp = QPushButton("Export…")
        exp.clicked.connect(self.export_results)
        head.addWidget(exp)
        rv.addLayout(head)

        self.tabs = QTabWidget()
        rv.addWidget(self.tabs, 1)
        split.addWidget(right)
        split.setStretchFactor(1, 1)
        split.setSizes([400, 1040])

        # summary tab
        summary = QWidget()
        sv = QVBoxLayout(summary)
        sv.setContentsMargins(10, 10, 10, 10)
        self.cards = CardGrid(CARDS, 4)
        sv.addWidget(self.cards)
        body = QSplitter(Qt.Horizontal)
        self.equity_canvas = ChartCanvas()
        body.addWidget(self.equity_canvas)
        self.metrics_model = DataFrameModel()
        mt = self.metrics_table = QTableView()
        mt.setModel(self.metrics_model)
        mt.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        mt.horizontalHeader().setStretchLastSection(True)
        mt.verticalHeader().setVisible(False)
        mt.setMinimumWidth(240)
        body.addWidget(mt)
        body.setSizes([760, 320])
        sv.addWidget(body, 1)
        self.tabs.addTab(summary, "Summary")

        # price tab
        price = QWidget()
        pv = QVBoxLayout(price)
        pv.setContentsMargins(10, 10, 10, 10)
        prow = QHBoxLayout()
        prow.addWidget(QLabel("Symbol"))
        self.price_symbol = QComboBox()
        self.price_symbol.currentTextChanged.connect(self._draw_price)
        prow.addWidget(self.price_symbol)
        prow.addWidget(QLabel("Chart"))
        self.price_style = QComboBox()
        self.price_style.addItem("Candles", "candles")
        self.price_style.addItem("Line", "line")
        self.price_style.currentIndexChanged.connect(self._draw_price)
        prow.addWidget(self.price_style)
        prow.addStretch(1)
        pv.addLayout(prow)
        self.price_canvas = ChartCanvas()
        pv.addWidget(self.price_canvas, 1)
        self.tabs.addTab(price, "Price && trades")

        # fills / trades
        self.fills_model = DataFrameModel()
        self.tabs.addTab(self._table(self.fills_model), "All fills")
        self.trades_model = DataFrameModel()
        self.tabs.addTab(self._table(self.trades_model), "Closed trades")

        self.sweep_tab = SweepTab(self)
        self.tabs.addTab(self.sweep_tab, "Parameter sweep")

        self._fixed_tabs = self.tabs.count()
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self._build_panels()

        # signals
        self.source_combo.currentIndexChanged.connect(self._source_changed)
        self.category_combo.currentTextChanged.connect(self._fill_strategies)
        self.strategy_combo.currentIndexChanged.connect(self._strategy_changed)
        self._fill_sources()
        self._fill_categories()

    def _table(self, model) -> QTableView:
        t = QTableView()
        t.setModel(model)
        t.setSortingEnabled(True)
        t.setAlternatingRowColors(True)
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.horizontalHeader().setStretchLastSection(True)
        t.verticalHeader().setDefaultSectionSize(24)
        return t

    def _build_panels(self) -> None:
        while self.tabs.count() > self._fixed_tabs:
            self.tabs.removeTab(self._fixed_tabs)
        self.panels = []
        for cls in sorted(REGISTRY.panels.values(), key=lambda c: getattr(c, "order", 100)):
            try:
                panel = cls()
                w = panel.create(self.tabs)
                self.tabs.addTab(w, panel.title.replace("&", "&&"))
                self.panels.append(panel)
            except Exception as exc:
                self.log_view.appendPlainText(f"panel {cls.__name__} failed: {exc}")
        self.tabs.addTab(self.log_view, "Log")

    # ------------------------------------------------------------ combos/forms
    def _fill_sources(self) -> None:
        cur = self.source_combo.currentData() or self.state.get("source", "yahoo")
        self.source_combo.blockSignals(True)
        self.source_combo.clear()
        for key, cls in REGISTRY.datasources.items():
            self.source_combo.addItem(cls.name, key)
        i = self.source_combo.findData(cur)
        self.source_combo.setCurrentIndex(max(0, i))
        self.source_combo.blockSignals(False)
        self._source_changed()

    def _source_changed(self) -> None:
        key = self.source_combo.currentData()
        if key is None:
            return
        cls = REGISTRY.datasources[key]
        self.source_desc.setText(cls.description)
        if self.source_form:
            self.source_form.setParent(None)
            self.source_form.deleteLater()
        saved = config.get(f"source.{key}", {}) or {}
        self.source_form = ParamForm(cls.params, saved)
        self.source_form_holder.addWidget(self.source_form)

    def _fill_categories(self) -> None:
        cats = sorted({getattr(c, "category", "Other") for c in REGISTRY.strategies.values()},
                      key=lambda c: ({"Equity": 0, "Options": 1}.get(c, 2), c))
        cur = self.category_combo.currentText() or self.state.get("category", "Equity")
        self.category_combo.blockSignals(True)
        self.category_combo.clear()
        self.category_combo.addItems(["All"] + cats)
        i = self.category_combo.findText(cur)
        self.category_combo.setCurrentIndex(max(0, i))
        self.category_combo.blockSignals(False)
        self._fill_strategies()

    def _fill_strategies(self) -> None:
        cat = self.category_combo.currentText()
        cur = self.strategy_combo.currentData() or self.state.get("strategy")
        self.strategy_combo.blockSignals(True)
        self.strategy_combo.clear()
        for key, cls in sorted(REGISTRY.strategies.items(), key=lambda kv: kv[1].name):
            if cat in ("All", "") or getattr(cls, "category", "") == cat:
                self.strategy_combo.addItem(cls.name, key)
        i = self.strategy_combo.findData(cur)
        self.strategy_combo.setCurrentIndex(max(0, i))
        self.strategy_combo.blockSignals(False)
        self._strategy_changed()

    def _strategy_changed(self) -> None:
        key = self.strategy_combo.currentData()
        if self.strategy_form:
            self.strategy_form.setParent(None)
            self.strategy_form.deleteLater()
            self.strategy_form = None
        if key is None:
            self.strategy_desc.setText("")
            return
        cls = REGISTRY.strategies[key]
        self.strategy_desc.setText(cls.description)
        saved = (self.state.get("strategy_params", {}) or {}).get(key, {})
        self.strategy_form = ParamForm(cls.params, saved)
        self.strategy_form_holder.addWidget(self.strategy_form)
        if hasattr(self, "sweep_tab"):
            self.sweep_tab.refresh()

    # ------------------------------------------------------------------ state
    def _restore(self) -> None:
        s = self.state
        if s.get("symbols"):
            self.symbols.setText(s["symbols"])
        for w, k in ((self.start, "start"), (self.end, "end")):
            if s.get(k):
                d = QDate.fromString(s[k], "yyyy-MM-dd")
                if d.isValid():
                    w.setDate(d)
        if s.get("interval"):
            self.interval.setCurrentText(s["interval"])

    def _save_state(self) -> None:
        sp = dict(self.state.get("strategy_params", {}) or {})
        key = self.strategy_combo.currentData()
        if key and self.strategy_form:
            sp[key] = self.strategy_form.values()
        self.state = {
            "source": self.source_combo.currentData(),
            "category": self.category_combo.currentText(),
            "strategy": key,
            "symbols": self.symbols.text(),
            "start": self.start.date().toString("yyyy-MM-dd"),
            "end": self.end.date().toString("yyyy-MM-dd"),
            "interval": self.interval.currentText(),
            "backtest": self.bt_form.values(),
            "options": self.opt_form.values(),
            "strategy_params": sp,
        }
        values = {"ui": self.state}
        if self.source_form:
            values[f"source.{self.source_combo.currentData()}"] = self.source_form.values()
        config.set_many(values)

    def open_universe(self):
        dlg = UniverseDialog(self)
        if dlg.exec() and dlg.symbols_text:
            self.symbols.setText(dlg.symbols_text)

    # -------------------------------------------------------------------- run
    def collect_inputs(self) -> dict | None:
        """Read the left-hand panel into ready-to-run objects, or show why that isn't possible."""
        try:
            syms = universe.expand_symbols(self.symbols.text())
        except universe.UniverseError as exc:
            QMessageBox.warning(self, "QuantDesk", str(exc))
            return None
        if not syms:
            QMessageBox.warning(self, "QuantDesk", "Enter at least one symbol.")
            return None
        start, end = self.start.date().toPython(), self.end.date().toPython()
        if start >= end:
            QMessageBox.warning(self, "QuantDesk", "The start date must be before the end date.")
            return None
        try:
            src_cls = REGISTRY.datasources[self.source_combo.currentData()]
            source = src_cls(**self.source_form.values())
            if not self.use_cache.isChecked():
                source.cacheable = False
            strat_cls = REGISTRY.strategies[self.strategy_combo.currentData()]
            params = self.strategy_form.values()
            strat_cls(**params)  # validate
            cfg = BacktestConfig(symbols=syms, start=start, end=end, interval=self.interval.currentText(),
                                 **self.bt_form.values(), **self.opt_form.values())
        except Exception as exc:
            QMessageBox.critical(self, "Invalid settings", str(exc))
            return None
        return {"symbols": syms, "source": source, "strategy_cls": strat_cls, "params": params, "cfg": cfg}

    def run(self) -> None:
        if self.worker and self.worker.isRunning():
            return
        inp = self.collect_inputs()
        if inp is None:
            return
        strategy = inp["strategy_cls"](**inp["params"])
        self._save_state()
        self.run_btn.setEnabled(False)
        self.run_btn.setText("Running…")
        self.progress.setValue(0)
        self.statusBar().showMessage(f"Running {strategy.name} on {', '.join(inp['symbols'])}…")
        self.worker = BacktestWorker(strategy, inp["source"], inp["cfg"], self)
        self.worker.progress.connect(lambda f: self.progress.setValue(int(f * 1000)))
        self.worker.message.connect(self.statusBar().showMessage)
        self.worker.done.connect(self._finished)
        self.worker.failed.connect(self._failed)
        self.worker.start()

    def _reset_run_button(self) -> None:
        self.run_btn.setEnabled(True)
        self.run_btn.setText("Run backtest")

    def _failed(self, msg: str) -> None:
        self._reset_run_button()
        self.progress.setValue(0)
        first = msg.split("\n", 1)[0]
        self.statusBar().showMessage(f"Backtest failed: {first}")
        self.log_view.appendPlainText(msg)
        QMessageBox.critical(self, "Backtest failed", first)

    def _finished(self, res) -> None:
        self._reset_run_button()
        self.results.append(res)
        label = f"#{len(self.results)}  {res.strategy_name} · {','.join(res.config.symbols)}"
        self.run_combo.addItem(label)
        self.run_combo.setCurrentIndex(self.run_combo.count() - 1)
        m = res.metrics
        self.statusBar().showMessage(
            f"Done: {m.get('Total return %', 0):+.1f}% total, Sharpe {m.get('Sharpe', 0):.2f}, "
            f"{len(res.fills)} fills")

    def _show_run(self, idx: int) -> None:
        if idx < 0 or idx >= len(self.results):
            return
        res = self.results[idx]
        self.current = res
        self.title.setText(res.title)
        m = res.metrics

        def pct(k, signed=True):
            v = m.get(k)
            if v is None:
                return "–", None
            return (f"{v:+.1f}%" if signed else f"{v:.1f}%"), (theme.UP if v >= 0 else theme.DOWN)

        cards = self.cards.cards
        for k in ("Total return %", "CAGR %", "Benchmark return %"):
            cards[k].set(*pct(k))
        cards["Max drawdown %"].set(f"{m.get('Max drawdown %', 0):.1f}%", theme.DOWN)
        sh = m.get("Sharpe", 0.0)
        cards["Sharpe"].set(f"{sh:.2f}", theme.UP if sh >= 1 else (theme.TEXT if sh >= 0 else theme.DOWN))
        wr = m.get("Win rate %")
        cards["Win rate %"].set(f"{wr:.1f}%" if wr is not None else "–")
        cards["Closed trades"].set(f"{int(m.get('Closed trades', 0)):,}")
        cards["Final equity"].set(f"${m.get('Final equity', 0):,.0f}")

        import pandas as pd
        rows = []
        for k, v in m.items():
            rows.append((k, f"{v:,.2f}" if isinstance(v, float) else f"{v:,}" if isinstance(v, int) else str(v)))
        rows += [(f"• {k}", str(v)) for k, v in res.strategy_params.items()]
        self.metrics_model.set_frame(pd.DataFrame(rows, columns=["Metric", "Value"]))
        self.metrics_table.resizeColumnToContents(0)
        self.equity_canvas.draw_with(charts.equity_chart, res)

        self.price_symbol.blockSignals(True)
        self.price_symbol.clear()
        self.price_symbol.addItems(res.config.symbols)
        self.price_symbol.blockSignals(False)
        self._draw_price()

        self.fills_model.set_frame(res.fills)
        self.trades_model.set_frame(res.fills.dropna(subset=["realized_pnl"]) if len(res.fills) else res.fills)
        self.log_view.setPlainText("\n".join(res.log) or "No log messages.")
        for p in self.panels:
            try:
                p.update(res)
            except Exception as exc:
                self.log_view.appendPlainText(f"panel {p.title} failed: {exc}")

    def _draw_price(self) -> None:
        res = getattr(self, "current", None)
        sym = self.price_symbol.currentText()
        if res is not None and sym:
            self.price_canvas.draw_with(charts.price_chart, res, sym, self.price_style.currentData())

    # ---------------------------------------------------------------- actions
    def export_results(self) -> None:
        res = getattr(self, "current", None)
        if res is None:
            QMessageBox.information(self, "Export", "Run a backtest first.")
            return
        d = QFileDialog.getExistingDirectory(self, "Export results to folder")
        if not d:
            return
        folder = Path(d) / f"quantdesk_{res.strategy_name.replace(' ', '_').replace('/', '-')}_{date.today():%Y%m%d}"
        paths = res.export(folder)
        self.equity_canvas.figure.savefig(folder / "equity.png", dpi=150)
        self.statusBar().showMessage(f"Exported {len(paths) + 1} files to {folder}")

    def save_chart(self) -> None:
        if getattr(self, "current", None) is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save chart", "equity.png", "PNG image (*.png)")
        if path:
            canvas = self.price_canvas if self.tabs.currentIndex() == 1 else self.equity_canvas
            canvas.figure.savefig(path, dpi=150)

    def reload_plugins(self) -> None:
        REGISTRY.reload_user_plugins()
        self._fill_sources()
        self._fill_categories()
        self._build_panels()
        if getattr(self, "current", None) is not None:
            self._show_run(self.run_combo.currentIndex())
        self.statusBar().showMessage("Plugins reloaded. " + self._plugin_summary())
        bad = [p for p in REGISTRY.plugins if not p.ok]
        if bad:
            self.show_plugins()

    def _plugin_summary(self) -> str:
        bad = sum(1 for p in REGISTRY.plugins if not p.ok)
        s = (f"{len(REGISTRY.strategies)} strategies · {len(REGISTRY.datasources)} data sources · "
             f"{len(REGISTRY.panels)} panels")
        return s + (f" · {bad} plugin(s) failed to load (Plugins > Loaded plugins)" if bad else "")

    def open_plugins_folder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(config.plugins_dir())))

    def new_strategy_template(self) -> None:
        name, ok = QInputDialog.getText(self, "New strategy", "Strategy name:", text="My strategy")
        if not ok or not name.strip():
            return
        from .templates import strategy_template
        key = "".join(ch if ch.isalnum() else "_" for ch in name.lower()).strip("_") or "my_strategy"
        path = config.plugins_dir() / f"{key}.py"
        if path.exists():
            QMessageBox.warning(self, "New strategy", f"{path} already exists.")
            return
        path.write_text(strategy_template(key, name.strip()))
        self.reload_plugins()
        QMessageBox.information(
            self, "New strategy",
            f"Created {path}\n\nEdit on_bar() in any editor, then use Plugins > Reload plugins "
            f"(Ctrl+Shift+R). It appears under the 'Custom' category.")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def show_plugins(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Loaded plugins")
        dlg.resize(760, 520)
        v = QVBoxLayout(dlg)
        tb = QTextBrowser()
        html = [f"<p>Plugin folder: <code>{config.plugins_dir()}</code></p><table cellpadding=4>"]
        for p in REGISTRY.plugins:
            color = theme.UP if p.ok else theme.DOWN
            provides = ", ".join(p.provides) or ("–" if p.ok else "")
            html.append(f"<tr><td style='color:{color}'>{'●'}</td><td><b>{p.name}</b><br>"
                        f"<span style='color:{theme.MUTED}'>{p.origin}</span></td><td>{provides}</td></tr>")
            if not p.ok:
                err = p.error.replace("<", "&lt;").replace("\n", "<br>")
                html.append(f"<tr><td></td><td colspan=2 style='color:{theme.DOWN}'><code>{err}</code></td></tr>")
        html.append("</table>")
        tb.setHtml("".join(html))
        v.addWidget(tb)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        dlg.exec()

    def about(self) -> None:
        QMessageBox.about(
            self, "About QuantDesk",
            f"<b>QuantDesk {__version__}</b><p>Desktop backtesting for equity and options strategies."
            f"</p><p>Extend it with plugins in <code>{config.plugins_dir()}</code> or installed "
            f"packages exposing the <code>quantdesk.plugins</code> entry point.</p>"
            f"<p style='color:{theme.MUTED}'>Backtests are simulations. Option prices are modeled "
            f"unless real option bars are available, and results do not predict future returns.</p>")

    def closeEvent(self, event) -> None:
        try:
            self._save_state()
        except Exception:
            pass
        if self.worker and self.worker.isRunning():
            self.worker.wait(3000)
        super().closeEvent(event)
