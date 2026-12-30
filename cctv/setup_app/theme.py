"""Tema visual moderno (oscuro) y utilidades de estilo para CCTV Setup."""
from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QFontDatabase
from PySide6.QtWidgets import QApplication

BG = "#0a1120"
SURFACE = "#111a2e"
SURFACE_2 = "#16233c"
SURFACE_3 = "#1d2c4a"
BORDER = "#23324f"
TEXT = "#e8eefc"
MUTED = "#93a4c3"
ACCENT = "#2ec4ff"
ACCENT_DARK = "#0ea5e9"
OK = "#34d399"
WARN = "#fbbf24"
DANGER = "#f87171"
PURPLE = "#a78bfa"


def pick_font_family() -> str:
    fams = set(QFontDatabase.families())
    for name in ("Segoe UI Variable", "Segoe UI", "Inter", "Noto Sans", "DejaVu Sans", "Arial"):
        if name in fams:
            return name
    return QApplication.font().family()


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    f = QFont(pick_font_family())
    f.setPointSize(10)
    app.setFont(f)
    app.setStyleSheet(QSS)


QSS = f"""
* {{
    outline: none;
}}
QMainWindow, QDialog, QWizard {{
    background-color: {BG};
    color: {TEXT};
}}
QWidget {{
    color: {TEXT};
    font-size: 10pt;
}}
QToolTip {{
    background-color: {SURFACE_3};
    color: {TEXT};
    border: 1px solid {BORDER};
    padding: 4px 6px;
}}
/* ---- Barra lateral ---- */
#Sidebar {{
    background-color: #0d1628;
    border-right: 1px solid {BORDER};
}}
#AppTitle {{
    font-size: 15pt;
    font-weight: 700;
    color: {TEXT};
}}
#AppSubtitle {{
    font-size: 9pt;
    color: {MUTED};
}}
QPushButton[nav="true"] {{
    text-align: left;
    padding: 11px 10px;
    border: 1px solid transparent;
    border-radius: 10px;
    background: transparent;
    color: {MUTED};
    font-size: 10pt;
    font-weight: 500;
}}
QPushButton[nav="true"]:hover {{
    background-color: {SURFACE};
    color: {TEXT};
}}
QPushButton[nav="true"]:checked {{
    background-color: {SURFACE_2};
    border: 1px solid #2a4a72;
    color: {TEXT};
    font-weight: 600;
}}
#NavSection {{
    color: #5f7396;
    font-size: 8.5pt;
    font-weight: 700;
    padding: 6px 14px 2px 14px;
    letter-spacing: 1px;
}}
/* ---- Cabecera ---- */
#PageTitle {{
    font-size: 19pt;
    font-weight: 700;
    color: {TEXT};
}}
#PageSubtitle {{
    font-size: 10pt;
    color: {MUTED};
}}
#HeaderBar {{
    background-color: transparent;
}}
/* ---- Tarjetas ---- */
QFrame#Card {{
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 14px;
}}
#CardTitle {{
    font-size: 12pt;
    font-weight: 600;
    color: {TEXT};
}}
#CardSubtitle {{
    font-size: 9.5pt;
    color: {MUTED};
}}
#StatTitle {{
    color: {MUTED};
    font-size: 9pt;
    font-weight: 600;
}}
#StatValue {{
    color: {TEXT};
    font-size: 20pt;
    font-weight: 700;
}}
#StatHint {{
    color: {MUTED};
    font-size: 8.5pt;
}}
#Muted {{
    color: {MUTED};
}}
#Mono {{
    font-family: "JetBrains Mono", "Cascadia Mono", "Consolas", "DejaVu Sans Mono", monospace;
    font-size: 9.5pt;
    color: #cfe0ff;
}}
/* ---- Botones ---- */
QPushButton {{
    background-color: {SURFACE_2};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 9px;
    padding: 8px 14px;
    font-weight: 500;
    min-height: 18px;
}}
QPushButton:hover {{
    background-color: {SURFACE_3};
    border-color: #34507c;
}}
QPushButton:pressed {{
    background-color: #142038;
}}
QPushButton:disabled {{
    color: #60718f;
    background-color: #101a2c;
    border-color: #1a2740;
}}
QPushButton[variant="primary"] {{
    background-color: {ACCENT_DARK};
    border: 1px solid {ACCENT};
    color: #04202e;
    font-weight: 700;
}}
QPushButton[variant="primary"]:hover {{
    background-color: {ACCENT};
}}
QPushButton[variant="primary"]:disabled {{
    background-color: #16405a;
    border-color: #16405a;
    color: #6e93a8;
}}
QPushButton[variant="danger"] {{
    background-color: #3a1620;
    border: 1px solid #7f2a3b;
    color: #ffb4c0;
}}
QPushButton[variant="danger"]:hover {{
    background-color: #4d1c29;
}}
QPushButton[variant="success"] {{
    background-color: #123a31;
    border: 1px solid #1f7a63;
    color: #9df5dd;
}}
QPushButton[variant="success"]:hover {{
    background-color: #17493d;
}}
QPushButton[variant="ghost"] {{
    background: transparent;
    border: 1px solid transparent;
    color: {MUTED};
}}
QPushButton[variant="ghost"]:hover {{
    background-color: {SURFACE_2};
    color: {TEXT};
}}
QPushButton[viewer="true"] {{
    background-color: #0f766e;
    border: 1px solid #14b8a6;
    color: #eafffb;
    font-weight: 700;
    padding: 11px 12px;
    font-size: 10.5pt;
}}
QPushButton[viewer="true"]:hover {{
    background-color: #0d9488;
}}
QPushButton[link="true"] {{
    background: transparent;
    border: none;
    color: {ACCENT};
    padding: 2px 4px;
    text-decoration: underline;
}}
/* ---- Entradas ---- */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit {{
    background-color: #0c1527;
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 7px 10px;
    selection-background-color: {ACCENT_DARK};
    selection-color: #04202e;
    min-height: 18px;
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus {{
    border: 1px solid {ACCENT};
}}
QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled, QDoubleSpinBox:disabled {{
    color: #6a7b99;
    background-color: #0a1222;
}}
QLineEdit[readOnly="true"] {{
    color: #b9c8e6;
    background-color: #0b1424;
}}
QComboBox::drop-down {{
    border: none;
    width: 26px;
}}
QComboBox QAbstractItemView {{
    background-color: #101b30;
    color: {TEXT};
    border: 1px solid {BORDER};
    selection-background-color: {SURFACE_3};
    outline: none;
    padding: 4px;
}}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
    background-color: {SURFACE_2};
    border: none;
    width: 18px;
}}
QCheckBox {{
    spacing: 9px;
    color: {TEXT};
}}
QCheckBox::indicator {{
    width: 18px;
    height: 18px;
    border-radius: 5px;
    border: 1px solid #3a4d72;
    background-color: #0c1527;
}}
QCheckBox::indicator:checked {{
    background-color: {ACCENT_DARK};
    border-color: {ACCENT};
    image: none;
}}
/* ---- Tablas ---- */
QTableWidget, QListWidget {{
    background-color: #0d1628;
    alternate-background-color: #101b30;
    border: 1px solid {BORDER};
    border-radius: 10px;
    gridline-color: #1a2740;
    selection-background-color: #153253;
    selection-color: {TEXT};
    padding: 2px;
}}
QTableWidget::item {{
    padding: 7px 8px;
    border: none;
}}
QHeaderView::section {{
    background-color: #0f1a2e;
    color: {MUTED};
    border: none;
    border-bottom: 1px solid {BORDER};
    padding: 8px 8px;
    font-weight: 600;
    font-size: 9pt;
}}
QTableCornerButton::section {{
    background-color: #0f1a2e;
    border: none;
}}
/* ---- Pestañas ---- */
QTabWidget::pane {{
    border: 1px solid {BORDER};
    border-radius: 10px;
    background-color: {SURFACE};
    top: -1px;
}}
QTabBar::tab {{
    background: transparent;
    color: {MUTED};
    padding: 9px 16px;
    border: 1px solid transparent;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
}}
QTabBar::tab:selected {{
    background: {SURFACE};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-bottom-color: {SURFACE};
}}
/* ---- Barras de progreso ---- */
QProgressBar {{
    background-color: #0c1527;
    border: 1px solid {BORDER};
    border-radius: 6px;
    text-align: center;
    color: {TEXT};
    height: 14px;
    font-size: 8.5pt;
}}
QProgressBar::chunk {{
    background-color: {ACCENT_DARK};
    border-radius: 5px;
}}
/* ---- Varios ---- */
QScrollArea {{
    border: none;
    background: transparent;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: #2a3b5c;
    border-radius: 5px;
    min-height: 30px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: #2a3b5c;
    border-radius: 5px;
    min-width: 30px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}
QGroupBox {{
    border: 1px solid {BORDER};
    border-radius: 10px;
    margin-top: 14px;
    padding-top: 12px;
    font-weight: 600;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: {MUTED};
}}
QMenu {{
    background-color: {SURFACE_2};
    color: {TEXT};
    border: 1px solid {BORDER};
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 20px;
    border-radius: 5px;
}}
QMenu::item:selected {{
    background-color: {SURFACE_3};
}}
QDialogButtonBox QPushButton {{
    min-width: 90px;
}}
"""
