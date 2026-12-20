"""Built-in result panels. They use the same API a third-party panel plugin would."""
from __future__ import annotations

import math

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHeaderView, QTableWidget, QTableWidgetItem

from quantdesk.core import register_panel
from quantdesk.core.metrics import monthly_returns
from quantdesk.ui import theme
from quantdesk.ui.panel import ResultPanel


@register_panel
class MonthlyReturnsPanel(ResultPanel):
    key = "monthly_returns"
    title = "Monthly returns"
    order = 10

    def create(self, parent):
        self.table = QTableWidget(parent)
        self.table.verticalHeader().setVisible(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        return self.table

    def update(self, result):
        tbl = monthly_returns(result.equity["equity"])
        self.table.clear()
        self.table.setRowCount(len(tbl))
        self.table.setColumnCount(len(tbl.columns))
        self.table.setHorizontalHeaderLabels(list(tbl.columns))
        self.table.setVerticalHeaderLabels([str(y) for y in tbl.index])
        for r in range(len(tbl)):
            for c in range(len(tbl.columns)):
                v = tbl.iat[r, c]
                item = QTableWidgetItem("" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:+.1f}%")
                item.setTextAlignment(Qt.AlignCenter)
                if isinstance(v, float) and not math.isnan(v):
                    strength = min(1.0, abs(v) / (8.0 if tbl.columns[c] != "Year" else 30.0))
                    base = QColor(theme.UP if v >= 0 else theme.DOWN)
                    base.setAlphaF(0.12 + 0.55 * strength)
                    item.setBackground(base)
                self.table.setItem(r, c, item)


@register_panel
class OptionActivityPanel(ResultPanel):
    """Premium collected/paid and outcomes for option trades."""

    key = "option_activity"
    title = "Options summary"
    order = 20

    def create(self, parent):
        self.table = QTableWidget(parent)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        return self.table

    def update(self, result):
        f = result.fills
        opt = f[f["multiplier"] > 1] if len(f) else f
        rows = []
        if len(opt):
            for sym, g in opt.groupby("symbol"):
                sold = -g.loc[(g["side"] == "SELL") & (g["kind"] == "option"), "value"].sum()
                bought = g.loc[(g["side"] == "BUY") & (g["kind"] == "option"), "value"].sum()
                rows.append((sym, "Option sales (open + close)", f"${sold:,.0f}"))
                rows.append((sym, "Option purchases (open + close)", f"${bought:,.0f}"))
                rows.append((sym, "Contracts traded", f"{g.loc[g['kind'] == 'option', 'qty'].sum():,.0f}"))
                rows.append((sym, "Expired worthless", f"{((g['kind'] == 'expiry') & (g['price'] == 0)).sum()}"))
                rows.append((sym, "Assigned / exercised", f"{g['kind'].isin(['assignment', 'exercise']).sum()}"))
                rows.append((sym, "Realized option P&L", f"${g['realized_pnl'].dropna().sum():,.0f}"))
        if not rows:
            rows = [("–", "No option trades in this run", "")]
        self.table.clear()
        self.table.setRowCount(len(rows))
        self.table.setColumnCount(3)
        self.table.setHorizontalHeaderLabels(["Symbol", "Metric", "Value"])
        for r, row in enumerate(rows):
            for c, v in enumerate(row):
                self.table.setItem(r, c, QTableWidgetItem(v))
