from __future__ import annotations

from PySide6.QtWidgets import QVBoxLayout, QWidget


class BasePage(QWidget):
    """Página de CCTV Setup.  La cabecera (título/subtítulo) vive en MainWindow."""

    def __init__(self, ctx, main_window=None):
        super().__init__()
        self.ctx = ctx
        self.main_window = main_window
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(26, 18, 26, 22)
        self.root.setSpacing(14)

    def refresh(self) -> None:  # pragma: no cover - interfaz
        pass

    def on_show(self) -> None:
        self.refresh()

    def notify(self, message: str, kind: str = "info") -> None:
        if self.main_window is not None and hasattr(self.main_window, "show_status_message"):
            self.main_window.show_status_message(message, kind)
