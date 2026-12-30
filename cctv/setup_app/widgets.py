"""Componentes reutilizables y utilidades de interfaz para CCTV Setup."""
from __future__ import annotations

import traceback
from typing import Callable, Optional

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QProgressDialog,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import theme

_ACTIVE_TASKS: set = set()


# ---------------------------------------------------------------------------
# Tarjetas
# ---------------------------------------------------------------------------

class Card(QFrame):
    def __init__(self, title: Optional[str] = None, subtitle: Optional[str] = None, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self._root = QVBoxLayout(self)
        self._root.setContentsMargins(18, 16, 18, 16)
        self._root.setSpacing(10)
        self.header_layout = QHBoxLayout()
        self.header_layout.setSpacing(10)
        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        if title:
            self.title_label = QLabel(title)
            self.title_label.setObjectName("CardTitle")
            text_col.addWidget(self.title_label)
        else:
            self.title_label = None
        if subtitle:
            self.subtitle_label = QLabel(subtitle)
            self.subtitle_label.setObjectName("CardSubtitle")
            self.subtitle_label.setWordWrap(True)
            text_col.addWidget(self.subtitle_label)
        else:
            self.subtitle_label = None
        if text_col.count():
            self.header_layout.addLayout(text_col, 1)
            self._root.addLayout(self.header_layout)
        self.body = QVBoxLayout()
        self.body.setSpacing(10)
        self._root.addLayout(self.body)

    def add(self, widget: QWidget, stretch: int = 0) -> QWidget:
        self.body.addWidget(widget, stretch)
        return widget

    def add_layout(self, layout) -> None:
        self.body.addLayout(layout)

    def add_header_widget(self, widget: QWidget) -> QWidget:
        self.header_layout.addWidget(widget, 0, Qt.AlignRight | Qt.AlignVCenter)
        return widget


class StatCard(QFrame):
    def __init__(self, title: str, value: str = "—", hint: str = "", accent: str = theme.ACCENT, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.setMinimumHeight(96)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(3)
        self.title = QLabel(title.upper())
        self.title.setObjectName("StatTitle")
        self.value = QLabel(value)
        self.value.setObjectName("StatValue")
        self.value.setStyleSheet(f"color: {accent};")
        self.hint = QLabel(hint)
        self.hint.setObjectName("StatHint")
        self.hint.setWordWrap(True)
        lay.addWidget(self.title)
        lay.addWidget(self.value)
        lay.addWidget(self.hint)

    def set_value(self, value: str, hint: Optional[str] = None) -> None:
        self.value.setText(value)
        if hint is not None:
            self.hint.setText(hint)


class Banner(QLabel):
    """Mensaje en línea (info / ok / warn / error)."""

    def __init__(self, text: str = "", kind: str = "info", parent=None):
        super().__init__(text, parent)
        self.setWordWrap(True)
        self.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.set_kind(kind)
        self.setVisible(bool(text))

    def set_kind(self, kind: str) -> None:
        colors = {
            "info": ("#0e2a44", "#1e5f8f", "#bfe6ff"),
            "ok": ("#0e2f29", "#1f7a63", "#a8f5df"),
            "warn": ("#33280f", "#8a6a1f", "#ffe2a0"),
            "error": ("#3a1620", "#8b2c40", "#ffc2cc"),
        }
        bg, border, fg = colors.get(kind, colors["info"])
        self.setStyleSheet(
            f"background-color: {bg}; border: 1px solid {border}; color: {fg}; "
            "border-radius: 8px; padding: 9px 12px;"
        )

    def show_message(self, text: str, kind: str = "info") -> None:
        self.set_kind(kind)
        self.setText(text)
        self.setVisible(bool(text))


class Pill(QLabel):
    def __init__(self, text: str = "", kind: str = "muted", parent=None):
        super().__init__(text, parent)
        self.setAlignment(Qt.AlignCenter)
        self.set_kind(kind)

    def set_kind(self, kind: str) -> None:
        colors = {
            "ok": ("#0f3a31", "#1f8a70", "#a7f3d0"),
            "warn": ("#3b2f12", "#9a7b22", "#fde68a"),
            "error": ("#401a25", "#a83a52", "#fecdd3"),
            "info": ("#0f2d48", "#2b7fb8", "#bae6fd"),
            "muted": ("#1a2740", "#2f4166", "#b6c6e3"),
        }
        bg, border, fg = colors.get(kind, colors["muted"])
        self.setStyleSheet(
            f"background-color: {bg}; border: 1px solid {border}; color: {fg}; "
            "border-radius: 10px; padding: 3px 10px; font-size: 8.8pt; font-weight: 600;"
        )

    def set_state(self, text: str, kind: str) -> None:
        self.set_kind(kind)
        self.setText(text)


class FieldRow(QWidget):
    """Etiqueta a la izquierda + control a la derecha con ayuda opcional."""

    def __init__(self, label: str, widget: QWidget, help_text: str = "", parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(3)
        row = QHBoxLayout()
        row.setSpacing(12)
        lbl = QLabel(label)
        lbl.setMinimumWidth(190)
        lbl.setWordWrap(True)
        row.addWidget(lbl, 0, Qt.AlignTop)
        row.addWidget(widget, 1)
        outer.addLayout(row)
        if help_text:
            h = QLabel(help_text)
            h.setObjectName("Muted")
            h.setWordWrap(True)
            h.setContentsMargins(202, 0, 0, 2)
            outer.addWidget(h)


class PasswordEdit(QWidget):
    def __init__(self, placeholder: str = "", parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.edit = QLineEdit()
        self.edit.setEchoMode(QLineEdit.Password)
        if placeholder:
            self.edit.setPlaceholderText(placeholder)
        self.toggle = QPushButton("Mostrar")
        self.toggle.setProperty("variant", "ghost")
        self.toggle.setCheckable(True)
        self.toggle.setFixedWidth(86)
        self.toggle.toggled.connect(self._toggle)
        lay.addWidget(self.edit, 1)
        lay.addWidget(self.toggle, 0)

    def _toggle(self, checked: bool) -> None:
        self.edit.setEchoMode(QLineEdit.Normal if checked else QLineEdit.Password)
        self.toggle.setText("Ocultar" if checked else "Mostrar")

    def text(self) -> str:
        return self.edit.text()

    def setText(self, value: str) -> None:
        self.edit.setText(value or "")

    def clear(self) -> None:
        self.edit.clear()

    def setPlaceholderText(self, text: str) -> None:
        self.edit.setPlaceholderText(text)


# ---------------------------------------------------------------------------
# Tareas en segundo plano
# ---------------------------------------------------------------------------

class Task(QThread):
    ok = Signal(object)
    err = Signal(str)

    def __init__(self, fn: Callable[[], object], parent=None):
        super().__init__(parent)
        self._fn = fn

    def run(self) -> None:  # noqa: D401
        try:
            result = self._fn()
        except Exception as exc:  # noqa: BLE001
            self.err.emit(str(exc) or exc.__class__.__name__)
        else:
            self.ok.emit(result)


def _wait_active_tasks_on_quit() -> None:
    """Evita destruir QThread en ejecución al cerrar la aplicación."""
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    while _ACTIVE_TASKS:
        task = next(iter(_ACTIVE_TASKS))
        try:
            if task.isRunning():
                task.wait(6000)
        except RuntimeError:
            pass
        _ACTIVE_TASKS.discard(task)
    if app is not None:
        app.processEvents()


def _ensure_quit_handler() -> None:
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None or getattr(app, "_cctv_quit_handler_installed", False):
        return
    app._cctv_quit_handler_installed = True
    app.aboutToQuit.connect(_wait_active_tasks_on_quit)


def run_task(
    parent: QWidget,
    fn: Callable[[], object],
    on_ok: Callable[[object], None],
    on_err: Optional[Callable[[str], None]] = None,
    busy_text: Optional[str] = None,
) -> Task:
    """Ejecuta fn en un hilo y llama a on_ok/on_err en el hilo de la interfaz."""
    _ensure_quit_handler()
    dlg: Optional[QProgressDialog] = None
    if busy_text:
        dlg = QProgressDialog(busy_text, "", 0, 0, parent)
        dlg.setWindowTitle("CCTV Setup")
        dlg.setCancelButton(None)
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        dlg.setMinimumWidth(420)
        dlg.show()

    task = Task(fn, parent)
    _ACTIVE_TASKS.add(task)

    def _close_dialog() -> None:
        if dlg is not None:
            try:
                dlg.close()
                dlg.deleteLater()
            except RuntimeError:
                pass

    def _ok(res) -> None:
        _close_dialog()
        try:
            on_ok(res)
        except Exception:  # noqa: BLE001
            traceback.print_exc()

    def _err(msg: str) -> None:
        _close_dialog()
        if on_err is not None:
            on_err(msg)
        else:
            QMessageBox.warning(parent, "Error", msg)

    def _finished() -> None:
        _ACTIVE_TASKS.discard(task)

    task.ok.connect(_ok)
    task.err.connect(_err)
    task.finished.connect(_finished)
    task.start()
    return task


# ---------------------------------------------------------------------------
# Diálogos de confirmación en español
# ---------------------------------------------------------------------------

def confirm(parent: QWidget, title: str, text: str, ok_text: str = "Aceptar", cancel_text: str = "Cancelar", danger: bool = False) -> bool:
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Warning if danger else QMessageBox.Question)
    box.setWindowTitle(title)
    box.setText(text)
    ok_btn = box.addButton(ok_text, QMessageBox.AcceptRole)
    cancel_btn = box.addButton(cancel_text, QMessageBox.RejectRole)
    box.setDefaultButton(cancel_btn)
    if danger:
        ok_btn.setProperty("variant", "danger")
    else:
        ok_btn.setProperty("variant", "primary")
    box.exec()
    return box.clickedButton() is ok_btn


def info(parent: QWidget, title: str, text: str) -> None:
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Information)
    box.setWindowTitle(title)
    box.setText(text)
    ok = box.addButton("Aceptar", QMessageBox.AcceptRole)
    ok.setProperty("variant", "primary")
    box.exec()


def error(parent: QWidget, title: str, text: str) -> None:
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Critical)
    box.setWindowTitle(title)
    box.setText(text)
    ok = box.addButton("Aceptar", QMessageBox.AcceptRole)
    ok.setProperty("variant", "primary")
    box.exec()


def label(text: str, object_name: str = "", wrap: bool = False, muted: bool = False) -> QLabel:
    lbl = QLabel(text)
    if object_name:
        lbl.setObjectName(object_name)
    if muted:
        lbl.setObjectName("Muted")
    lbl.setWordWrap(wrap)
    return lbl


def make_scroll_page() -> tuple[QScrollArea, QWidget, QVBoxLayout]:
    """Área de desplazamiento vertical con fondo del tema (sin halos blancos).

    El fondo se pinta con la paleta del viewport, no con hojas de estilo
    heredadas: así no se sobrescribe el fondo de botones ni tarjetas hijos.
    """
    from PySide6.QtGui import QColor, QPalette

    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    pal = scroll.viewport().palette()
    pal.setColor(QPalette.ColorRole.Window, QColor(theme.BG))
    pal.setColor(QPalette.ColorRole.Base, QColor(theme.BG))
    scroll.viewport().setPalette(pal)
    scroll.viewport().setAutoFillBackground(True)
    inner = QWidget()
    # QScrollArea activa autoFillBackground en su widget: usar la paleta (no QSS)
    ip = inner.palette()
    ip.setColor(QPalette.ColorRole.Window, QColor(theme.BG))
    ip.setColor(QPalette.ColorRole.Base, QColor(theme.BG))
    inner.setPalette(ip)
    inner.setAutoFillBackground(True)
    col = QVBoxLayout(inner)
    col.setContentsMargins(0, 0, 8, 0)
    col.setSpacing(14)
    scroll.setWidget(inner)
    return scroll, inner, col


def hline() -> QFrame:
    line = QFrame()
    line.setFrameShape(QFrame.HLine)
    line.setStyleSheet(f"color: {theme.BORDER}; background-color: {theme.BORDER}; max-height: 1px; border: none;")
    return line


def flat_button(text: str, variant: str = "", tooltip: str = "") -> QPushButton:
    btn = QPushButton(text)
    if variant:
        btn.setProperty("variant", variant)
    if tooltip:
        btn.setToolTip(tooltip)
    btn.setCursor(Qt.PointingHandCursor)
    return btn
