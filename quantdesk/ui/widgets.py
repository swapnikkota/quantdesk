"""Reusable widgets: auto-generated parameter forms, pandas table model, chart canvas, metric cards."""
from __future__ import annotations

import math
from typing import Any

import matplotlib

matplotlib.use("QtAgg")
import pandas as pd
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QFrame,
                               QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox,
                               QVBoxLayout, QWidget)

from quantdesk.core.params import (BoolParam, ChoiceParam, FloatParam, IntParam, Param, SecretParam,
                                   StrParam)

from . import theme

INT_MAX = 2 ** 31 - 1


class ParamForm(QWidget):
    """Builds an input form from a list of ``Param`` declarations."""

    def __init__(self, params: list[Param], values: dict | None = None, parent=None) -> None:
        super().__init__(parent)
        self.params = list(params)
        self.editors: dict[str, QWidget] = {}
        lay = QFormLayout(self)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setLabelAlignment(Qt.AlignLeft)
        lay.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        lay.setRowWrapPolicy(QFormLayout.DontWrapRows)
        lay.setHorizontalSpacing(10)
        lay.setVerticalSpacing(6)
        values = values or {}
        for p in self.params:
            ed = self._editor(p)
            self.editors[p.name] = ed
            self._set(p, ed, values.get(p.name, p.default))
            label = QLabel(p.display)
            label.setWordWrap(True)
            label.setMinimumWidth(110)
            if p.help:
                label.setToolTip(p.help)
                ed.setToolTip(p.help)
            lay.addRow(label, self._wrap(p, ed))
        if not self.params:
            lab = QLabel("No settings")
            lab.setObjectName("muted")
            lay.addRow(lab)

    def _editor(self, p: Param) -> QWidget:
        if isinstance(p, BoolParam):
            return QCheckBox()
        if isinstance(p, IntParam):
            w = QSpinBox()
            w.setMinimumWidth(90)
            w.setRange(max(-INT_MAX, int(p.min)), min(INT_MAX, int(p.max)))
            w.setSingleStep(p.step)
            return w
        if isinstance(p, FloatParam):
            w = QDoubleSpinBox()
            w.setMinimumWidth(90)
            digits = max(0, -math.floor(math.log10(p.step))) if p.step > 0 else 2
            w.setDecimals(min(p.decimals, max(2, digits)))
            w.setRange(p.min, p.max)
            w.setSingleStep(p.step)
            return w
        if isinstance(p, ChoiceParam):
            w = QComboBox()
            w.addItems([str(c) for c in p.choices])
            return w
        w = QLineEdit()
        if isinstance(p, SecretParam):
            w.setEchoMode(QLineEdit.Password)
            w.setPlaceholderText("not set")
        return w

    def _wrap(self, p: Param, ed: QWidget) -> QWidget:
        if isinstance(p, StrParam) and not isinstance(p, SecretParam) and (
                p.name.endswith("folder") or p.name.endswith("dir")):
            box = QWidget()
            h = QHBoxLayout(box)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(ed, 1)
            b = QPushButton("…")
            b.setFixedWidth(30)
            b.clicked.connect(lambda: self._browse(ed))
            h.addWidget(b)
            return box
        return ed

    def _browse(self, ed: QLineEdit) -> None:
        d = QFileDialog.getExistingDirectory(self, "Choose folder", ed.text())
        if d:
            ed.setText(d)

    @staticmethod
    def _set(p: Param, ed: QWidget, v: Any) -> None:
        try:
            v = p.coerce(v)
        except Exception:
            v = p.default
        if isinstance(ed, QCheckBox):
            ed.setChecked(bool(v))
        elif isinstance(ed, (QSpinBox, QDoubleSpinBox)):
            ed.setValue(v)
        elif isinstance(ed, QComboBox):
            i = ed.findText(str(v))
            ed.setCurrentIndex(max(0, i))
        else:
            ed.setText("" if v is None else str(v))

    def values(self) -> dict[str, Any]:
        out = {}
        for p in self.params:
            ed = self.editors[p.name]
            if isinstance(ed, QCheckBox):
                out[p.name] = ed.isChecked()
            elif isinstance(ed, (QSpinBox, QDoubleSpinBox)):
                out[p.name] = ed.value()
            elif isinstance(ed, QComboBox):
                out[p.name] = ed.currentText()
            else:
                out[p.name] = ed.text()
        return out


class DataFrameModel(QAbstractTableModel):
    def __init__(self, df: pd.DataFrame | None = None, parent=None) -> None:
        super().__init__(parent)
        self._df = df if df is not None else pd.DataFrame()

    def set_frame(self, df: pd.DataFrame) -> None:
        self.beginResetModel()
        self._df = df.reset_index(drop=True)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return len(self._df)

    def columnCount(self, parent=QModelIndex()):
        return len(self._df.columns)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        v = self._df.iat[index.row(), index.column()]
        col = self._df.columns[index.column()]
        if role == Qt.DisplayRole:
            if v is None or (isinstance(v, float) and math.isnan(v)):
                return ""
            if isinstance(v, float):
                return f"{v:,.2f}"
            if isinstance(v, pd.Timestamp):
                return v.strftime("%Y-%m-%d")
            return str(v)
        if role == Qt.TextAlignmentRole and isinstance(v, (int, float)):
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if role == Qt.ForegroundRole:
            if col in ("realized_pnl",) and isinstance(v, float) and not math.isnan(v):
                return QColor(theme.UP if v > 0 else theme.DOWN)
            if col == "side":
                return QColor(theme.UP if v == "BUY" else theme.DOWN)
        return None

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role != Qt.DisplayRole:
            return None
        if orientation == Qt.Horizontal:
            return str(self._df.columns[section]).replace("_", " ").capitalize()
        return str(section + 1)

    def sort(self, column, order=Qt.AscendingOrder):
        if self._df.empty:
            return
        self.layoutAboutToBeChanged.emit()
        self._df = self._df.sort_values(self._df.columns[column], ascending=order == Qt.AscendingOrder,
                                        na_position="last", kind="mergesort").reset_index(drop=True)
        self.layoutChanged.emit()


class ChartCanvas(FigureCanvasQTAgg):
    def __init__(self, parent=None) -> None:
        with matplotlib.rc_context(theme.mpl_style()):
            self.figure = Figure(figsize=(8, 5), dpi=100)
        super().__init__(self.figure)
        self.setParent(parent)

    def draw_with(self, fn, *args, **kwargs) -> None:
        with matplotlib.rc_context(theme.mpl_style()):
            self.figure.clear()
            self.figure.set_facecolor(theme.PANEL)
            fn(self.figure, *args, **kwargs)
        self.draw_idle()


class MetricCard(QFrame):
    def __init__(self, label: str, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 8, 12, 8)
        v.setSpacing(2)
        self.value = QLabel("–")
        self.value.setObjectName("cardValue")
        self.caption = QLabel(label)
        self.caption.setObjectName("cardLabel")
        v.addWidget(self.value)
        v.addWidget(self.caption)

    def set(self, text: str, color: str | None = None) -> None:
        self.value.setText(text)
        self.value.setStyleSheet(f"color: {color};" if color else "")


class CardGrid(QWidget):
    def __init__(self, labels: list[str], columns: int = 4, parent=None) -> None:
        super().__init__(parent)
        g = QGridLayout(self)
        g.setContentsMargins(0, 0, 0, 0)
        g.setSpacing(8)
        self.cards = {}
        for i, lab in enumerate(labels):
            c = MetricCard(lab)
            self.cards[lab] = c
            g.addWidget(c, i // columns, i % columns)
