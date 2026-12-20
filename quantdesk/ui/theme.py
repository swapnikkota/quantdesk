"""Colours shared by Qt widgets and matplotlib charts."""
from __future__ import annotations

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

BG = "#14161b"
PANEL = "#1c1f26"
RAISED = "#242833"
BORDER = "#303544"
TEXT = "#e4e7ee"
MUTED = "#8c93a6"
ACCENT = "#3fb8a6"      # equity curve, primary actions
ACCENT_DIM = "#2a7c71"
BENCH = "#7d8597"
UP = "#4cc38a"
DOWN = "#e5606b"
OPTION = "#e0a84a"
ASSIGN = "#b48cf2"

STYLESHEET = f"""
QWidget {{ background: {BG}; color: {TEXT}; font-size: 13px; }}
QMainWindow::separator {{ background: {BORDER}; width: 1px; }}
QGroupBox {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 8px;
            margin-top: 14px; padding: 12px 10px 8px 10px; font-weight: 600; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {MUTED};
                   text-transform: uppercase; letter-spacing: 1px; font-size: 11px; }}
QGroupBox QWidget {{ background: transparent; }}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QDateEdit, QPlainTextEdit {{
    background: {RAISED}; border: 1px solid {BORDER}; border-radius: 5px; padding: 4px 6px;
    selection-background-color: {ACCENT_DIM}; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QDateEdit:focus {{
    border-color: {ACCENT}; }}
QComboBox QAbstractItemView {{ background: {RAISED}; border: 1px solid {BORDER};
    selection-background-color: {ACCENT_DIM}; }}
QPushButton {{ background: {RAISED}; border: 1px solid {BORDER}; border-radius: 6px; padding: 6px 12px; }}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton#primary {{ background: {ACCENT}; color: #0b1714; border: none; font-weight: 700;
    font-size: 14px; padding: 10px; }}
QPushButton#primary:hover {{ background: #52cbb9; }}
QPushButton#primary:disabled {{ background: {ACCENT_DIM}; color: {MUTED}; }}
QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 6px; top: -1px; background: {PANEL}; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 8px 14px; border: none;
    border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}
QTabBar::tab:hover {{ color: {TEXT}; }}
QTableView {{ background: {PANEL}; alternate-background-color: #20242c; gridline-color: {BORDER};
    border: none; selection-background-color: {ACCENT_DIM}; }}
QHeaderView::section {{ background: {RAISED}; color: {MUTED}; border: none;
    border-right: 1px solid {BORDER}; padding: 5px; font-weight: 600; }}
QProgressBar {{ background: {RAISED}; border: none; border-radius: 3px; height: 6px; text-align: center; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}
QScrollArea {{ border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QMenuBar {{ background: {PANEL}; }}
QMenuBar::item:selected, QMenu::item:selected {{ background: {ACCENT_DIM}; }}
QMenu {{ background: {RAISED}; border: 1px solid {BORDER}; }}
QStatusBar {{ background: {PANEL}; color: {MUTED}; }}
QLabel#muted {{ color: {MUTED}; font-size: 12px; }}
QLabel#h1 {{ font-size: 17px; font-weight: 700; }}
QFrame#card {{ background: {RAISED}; border: 1px solid {BORDER}; border-radius: 8px; }}
QLabel#cardValue {{ font-size: 20px; font-weight: 700; background: transparent; }}
QLabel#cardLabel {{ color: {MUTED}; font-size: 11px; background: transparent; }}
QCheckBox::indicator {{ width: 15px; height: 15px; border: 1px solid {BORDER}; border-radius: 3px;
    background: {RAISED}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QToolTip {{ background: {RAISED}; color: {TEXT}; border: 1px solid {BORDER}; }}
"""


def apply(app: QApplication) -> None:
    app.setStyle("Fusion")
    pal = QPalette()
    for role, col in [(QPalette.Window, BG), (QPalette.Base, RAISED), (QPalette.AlternateBase, PANEL),
                      (QPalette.Text, TEXT), (QPalette.WindowText, TEXT), (QPalette.Button, RAISED),
                      (QPalette.ButtonText, TEXT), (QPalette.Highlight, ACCENT_DIM),
                      (QPalette.HighlightedText, TEXT), (QPalette.ToolTipBase, RAISED),
                      (QPalette.ToolTipText, TEXT), (QPalette.PlaceholderText, MUTED)]:
        pal.setColor(role, QColor(col))
    app.setPalette(pal)
    app.setStyleSheet(STYLESHEET)


def mpl_style() -> dict:
    return {
        "figure.facecolor": PANEL, "axes.facecolor": PANEL, "savefig.facecolor": PANEL,
        "axes.edgecolor": BORDER, "axes.labelcolor": MUTED, "text.color": TEXT,
        "xtick.color": MUTED, "ytick.color": MUTED, "grid.color": BORDER, "grid.alpha": 0.6,
        "axes.grid": True, "grid.linewidth": 0.6, "axes.spines.top": False, "axes.spines.right": False,
        "font.size": 9, "legend.frameon": False, "legend.labelcolor": TEXT,
    }
