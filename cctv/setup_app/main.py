"""Punto de entrada de CCTV Setup."""
from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from ..logging_utils import setup_logging
from ..ui_icon import make_icon
from ..version import APP_NAME, APP_VERSION
from .context import SetupContext
from .main_window import SetupWindow
from .theme import apply_theme


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    if "--version" in argv:
        print(f"{APP_NAME} Setup {APP_VERSION}")
        return 0
    setup_logging()
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(argv)
    app.setApplicationName("CCTV Setup")
    app.setApplicationDisplayName("CCTV Setup")
    app.setOrganizationName("CCTV Desktop")
    app.setWindowIcon(make_icon())
    apply_theme(app)

    try:
        ctx = SetupContext()
    except Exception as exc:  # noqa: BLE001
        from PySide6.QtWidgets import QMessageBox

        QMessageBox.critical(None, "CCTV Setup", f"No se pudo iniciar la aplicación:\n{exc}")
        return 1
    win = SetupWindow(ctx)
    win.show()

    if not ctx.config.is_configured():
        win.run_first_run_wizard()
    else:
        # Si Agent DVR se actualizó desde la última vez, copia de seguridad automática
        ctx.sync_cameras_to_config()
        msg = ctx.check_backup_on_version_change()
        if msg:
            win.show_status_message(msg, "info")
            win.refresh_header()

    smoke = __import__("os").environ.get("CCTV_SMOKE_SCREENSHOT", "")
    if smoke:
        from PySide6.QtCore import QTimer

        def _snap() -> None:
            try:
                win.grab().save(smoke)
            finally:
                app.quit()

        QTimer.singleShot(int(__import__("os").environ.get("CCTV_SMOKE_DELAY_MS", "3500")), _snap)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
