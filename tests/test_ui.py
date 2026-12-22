"""Headless window tests: build the real UI, feed it results and make sure every tab renders."""
import os
from datetime import date

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QUANTDESK_NO_UPDATE_CHECK"] = "1"

from PySide6.QtWidgets import QApplication  # noqa: E402

from quantdesk.core import REGISTRY, BacktestConfig, run_backtest, sweep  # noqa: E402


@pytest.fixture(scope="module")
def win():
    app = QApplication.instance() or QApplication([])
    from quantdesk.ui import theme
    from quantdesk.ui.main_window import MainWindow

    theme.apply(app)
    REGISTRY.discover()
    w = MainWindow()
    w.show()
    yield w
    w.close()


def _run(key, symbols, **params):
    cls = REGISTRY.strategies[key]
    cfg = BacktestConfig(symbols=symbols, start=date(2022, 1, 1), end=date(2023, 12, 31))
    return run_backtest(cls(**params), REGISTRY.datasources["synthetic"](), cfg)


@pytest.mark.parametrize("key,symbols", [("ma_cross", ["AAA", "BBB"]), ("covered_call", ["AAA"])])
def test_all_tabs_render_for_equity_and_options(win, key, symbols):
    win.log_view.clear()
    win.results.append(_run(key, symbols))
    win.run_combo.addItem(key)
    win.run_combo.setCurrentIndex(win.run_combo.count() - 1)      # triggers _show_run
    text = win.log_view.toPlainText()
    assert "failed" not in text, text
    names = [win.tabs.tabText(i) for i in range(win.tabs.count())]
    assert {"Risk report", "Parameter sweep", "Monthly returns"} <= set(names)
    for style in (0, 1):                                           # candles, then line
        win.price_style.setCurrentIndex(style)
        win.price_canvas.draw()
    for i in range(win.tabs.count()):
        win.tabs.setCurrentIndex(i)
        QApplication.processEvents()


def test_sweep_tab_lists_numeric_params_and_shows_results(win):
    win.source_combo.setCurrentIndex(win.source_combo.findData("synthetic"))
    win.category_combo.setCurrentText("Equity")
    win.strategy_combo.setCurrentIndex(win.strategy_combo.findData("ma_cross"))
    tab = win.sweep_tab
    assert tab.axis1.combo.findData("fast") >= 0 and tab.axis1.combo.findData("allocation") >= 0
    assert tab.axis1.combo.findData("ma_type") < 0                  # choice params are not sweepable

    inp = win.collect_inputs()
    assert inp is not None and inp["symbols"]
    axes = [sweep.Axis("fast", [10, 20]), sweep.Axis("slow", [60, 120])]
    inp["cfg"].start, inp["cfg"].end = date(2021, 1, 1), date(2023, 12, 31)
    res = sweep.run_sweep(inp["strategy_cls"], inp["params"], axes, inp["cfg"], inp["source"],
                          "Sharpe", holdout=0.3)
    tab._done(res)
    assert tab.table.rowCount() == 4 and "held-out" in tab.verdict.text()
    tab.table.selectRow(1)
    tab.apply_selected()
    chosen = res.table.iloc[1]
    assert win.strategy_form.values()["fast"] == int(chosen["fast"])
    assert win.strategy_form.values()["slow"] == int(chosen["slow"])


def test_one_parameter_sweep_draws_a_line(win):
    res = sweep.run_sweep(REGISTRY.strategies["ma_cross"], {"slow": 100}, [sweep.Axis("fast", [5, 10, 20])],
                          BacktestConfig(symbols=["AAA"], start=date(2022, 1, 1), end=date(2023, 12, 31)),
                          REGISTRY.datasources["synthetic"](), "Total return %")
    win.sweep_tab._done(res)
    assert win.sweep_tab.table.rowCount() == 3


def test_universe_dialog_and_symbols_box(win, tmp_path, monkeypatch):
    from quantdesk.core import universe as u
    from quantdesk.ui.universe_dialog import UniverseDialog

    monkeypatch.setenv("QUANTDESK_HOME", str(tmp_path))
    uni = u.Universe(top_n=2, by_sector={"Tech": ["AAA", "BBB"], "Energy": ["CCC"]})
    u.save_universe("demo", uni)
    dlg = UniverseDialog(win)
    assert dlg.saved.currentText() == "demo"
    dlg.load()
    dlg.show()
    assert not dlg.grab().isNull()  # really paints (a clashing attribute name once crashed here)
    assert dlg.table.rowCount() == 2 and dlg.use_btn.isEnabled()
    dlg.use()
    assert dlg.symbols_text == "AAA, BBB, CCC"
    win.symbols.setText("@demo, SPY")
    win.start.setDate(win.end.date().addYears(-2))
    inp = win.collect_inputs()
    assert inp["symbols"] == ["AAA", "BBB", "CCC", "SPY"]
    win.symbols.setText("@nope")
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    assert win.collect_inputs() is None
    win.symbols.setText("SPY")


def test_universe_dialog_filters_import_export(win, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    from quantdesk.core import universe as u
    from quantdesk.ui.universe_dialog import UniverseDialog

    monkeypatch.setenv("QUANTDESK_HOME", str(tmp_path))
    dlg = UniverseDialog(win)
    f = dlg.filters()
    assert (f.min_price, f.min_dollar_volume, f.min_years, f.max_corr) == (10.0, 20e6, 5.0, 0.9)
    dlg.dedupe.setChecked(False)
    dlg.min_price.setValue(0)
    f = dlg.filters()
    assert f.max_corr == 1.0 and f.min_price == 0 and not f.uses_corr
    lst = tmp_path / "mylist.csv"
    lst.write_text("Symbol,Sector\nAAA,Tech\nBBB,Tech\nCCC,Energy\n")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(lst), ""))
    dlg.import_file()
    assert dlg.current.symbols == ["AAA", "BBB", "CCC"] and dlg.name.text() == "mylist"
    assert dlg.export_btn.isEnabled() and dlg.corr_btn.isEnabled()
    out = tmp_path / "out.csv"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
    dlg.export_file()
    assert out.read_text().splitlines()[0] == "Sector,Rank,Symbol"
    dlg.save()
    assert u.list_universes() == ["mylist"]
    dlg.show()
    assert not dlg.grab().isNull()
