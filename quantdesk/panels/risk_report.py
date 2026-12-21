"""Risk report tab: return distribution, rolling Sharpe, drawdown episodes and risk statistics."""
from __future__ import annotations

import math

import matplotlib.dates as mdates
import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QHBoxLayout, QHeaderView, QLabel, QSplitter, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from quantdesk.core import register_panel
from quantdesk.core import risk
from quantdesk.ui import theme
from quantdesk.ui.panel import ResultPanel
from quantdesk.ui.widgets import ChartCanvas

WINDOW = 60


def _draw(fig, result):
    eq = result.equity["equity"]
    rets = risk.bar_returns(eq)
    interval = result.config.interval
    gs = fig.add_gridspec(1, 3, width_ratios=[1, 1.4, 1.4], wspace=0.28)
    ax1, ax2, ax3 = (fig.add_subplot(g) for g in gs)

    # distribution of bar returns with VaR / CVaR
    if len(rets) > 5:
        pct = rets * 100
        ax1.hist(pct, bins=min(60, max(15, len(pct) // 15)), color=theme.ACCENT, alpha=0.85)
        v, c = risk.var_cvar(rets)
        if not math.isnan(v):
            ax1.axvline(v * 100, color=theme.OPTION, lw=1.2, label=f"VaR 95%  {v*100:.2f}%")
            ax1.axvline(c * 100, color=theme.DOWN, lw=1.2, label=f"CVaR 95%  {c*100:.2f}%")
            ax1.legend(loc="upper right", fontsize=8)
    ax1.set_title("Return per bar (%)", loc="left", color=theme.TEXT, fontsize=10, fontweight="bold")

    # rolling Sharpe
    rs = risk.rolling_sharpe(rets, WINDOW, interval).dropna()
    if len(rs):
        ax2.plot(rs.index, rs.values, color=theme.ACCENT, lw=1.3)
        ax2.axhline(0, color=theme.BORDER, lw=0.8)
        ax2.fill_between(rs.index, rs.values, 0, where=rs.values < 0, color=theme.DOWN, alpha=0.25, lw=0)
    ax2.set_title(f"Rolling Sharpe ({WINDOW} bars)", loc="left", color=theme.TEXT, fontsize=10,
                  fontweight="bold")

    # rolling volatility
    rv = risk.rolling_volatility(rets, WINDOW, interval).dropna()
    if len(rv):
        ax3.plot(rv.index, rv.values, color=theme.OPTION, lw=1.3)
        ax3.fill_between(rv.index, rv.values, 0, color=theme.OPTION, alpha=0.15, lw=0)
    ax3.set_title(f"Rolling volatility, annualised % ({WINDOW} bars)", loc="left", color=theme.TEXT,
                  fontsize=10, fontweight="bold")
    for ax in (ax2, ax3):
        ax.tick_params(axis="x", labelrotation=0, labelsize=8)
        loc = mdates.AutoDateLocator(minticks=3, maxticks=5)
        ax.xaxis.set_major_locator(loc)
        ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(loc))
    fig.subplots_adjust(left=0.05, right=0.99, top=0.88, bottom=0.14)


def _fmt(v) -> str:
    if isinstance(v, str):
        return v
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "–"
    if isinstance(v, int):
        return f"{v:,}"
    return f"{v:,.2f}"


@register_panel
class RiskReportPanel(ResultPanel):
    key = "risk_report"
    title = "Risk report"
    order = 5

    def create(self, parent):
        root = QWidget(parent)
        v = QVBoxLayout(root)
        v.setContentsMargins(8, 8, 8, 8)
        self.canvas = ChartCanvas(root)
        self.canvas.setMinimumHeight(240)
        v.addWidget(self.canvas, 3)

        row = QSplitter(Qt.Horizontal)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lab = QLabel("Risk statistics")
        lab.setObjectName("h1")
        lv.addWidget(lab)
        self.stats = QTableWidget()
        self.stats.setColumnCount(2)
        self.stats.setHorizontalHeaderLabels(["Statistic", "Value"])
        self.stats.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.stats.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.stats.verticalHeader().setVisible(False)
        self.stats.setEditTriggers(QTableWidget.NoEditTriggers)
        lv.addWidget(self.stats)
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        lab2 = QLabel("Deepest drawdowns")
        lab2.setObjectName("h1")
        rv.addWidget(lab2)
        self.dd = QTableWidget()
        self.dd.verticalHeader().setVisible(False)
        self.dd.setEditTriggers(QTableWidget.NoEditTriggers)
        rv.addWidget(self.dd)
        self.note = QLabel("")
        self.note.setObjectName("muted")
        self.note.setWordWrap(True)
        rv.addWidget(self.note)
        row.addWidget(left)
        row.addWidget(right)
        row.setSizes([420, 620])
        v.addWidget(row, 2)
        return root

    def update(self, result):
        self.canvas.draw_with(_draw, result)
        s = risk.summary(result.equity, result.config.interval)
        self.stats.setRowCount(len(s))
        for r, (k, val) in enumerate(s.items()):
            self.stats.setItem(r, 0, QTableWidgetItem(k))
            it = QTableWidgetItem(_fmt(val))
            it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.stats.setItem(r, 1, it)

        d = risk.drawdown_periods(result.equity["equity"], 5)
        cols = list(d.columns)
        self.dd.clear()
        self.dd.setColumnCount(len(cols))
        self.dd.setHorizontalHeaderLabels(cols)
        self.dd.setRowCount(len(d))
        self.dd.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        for r in range(len(d)):
            for c, name in enumerate(cols):
                val = d.iat[r, c]
                if isinstance(val, pd.Timestamp):
                    txt = val.strftime("%Y-%m-%d")
                elif val is pd.NaT or (isinstance(val, float) and math.isnan(val)):
                    txt = "not yet"
                elif name == "Depth %":
                    txt = f"{val:.1f}%"
                else:
                    txt = f"{int(val):,}"
                item = QTableWidgetItem(txt)
                item.setTextAlignment(Qt.AlignCenter)
                if name == "Depth %":
                    item.setForeground(QColor(theme.DOWN))
                self.dd.setItem(r, c, item)
        self.note.setText(
            "VaR/CVaR are per bar (a day on daily data), measured from this run's own history, "
            "so they understate losses worse than anything the test period contained.")
