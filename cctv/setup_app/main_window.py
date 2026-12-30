"""Ventana principal de CCTV Setup."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import paths
from ..ui_icon import make_icon
from ..version import APP_NAME, APP_VERSION, VIEWER_EXE_NAME
from . import theme
from .pages.cameras import CamerasPage
from .pages.general import GeneralPage
from .pages.recording import RecordingPage
from .pages.status import StatusPage
from .pages.storage import StoragePage
from .widgets import Pill, error

PAGES = [
    ("cameras", "Cámaras", "Administra las cámaras IP, RTSP y ONVIF conectadas a Agent DVR.", CamerasPage),
    ("storage", "Almacenamiento", "Ubicación de las grabaciones, espacio en disco y retención automática.", StoragePage),
    ("recording", "Grabaciones", "Modo de grabación por cámara, duración de segmentos y calidad de grabación.", RecordingPage),
    ("general", "Configuración general", "Servidor Agent DVR, acceso a la API, preferencias de CCTV Viewer y copias de seguridad.", GeneralPage),
    ("status", "Estado del sistema", "Estado del servicio, recursos del equipo, cámaras y actividad reciente.", StatusPage),
]


class SetupWindow(QMainWindow):
    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle("CCTV Setup · Administración de videovigilancia")
        self.setWindowIcon(make_icon())
        self.resize(1380, 880)
        self.setMinimumSize(1120, 720)
        self.pages: dict[str, QWidget] = {}
        self.nav_buttons: dict[str, QPushButton] = {}
        self.current_key = "cameras"
        self._wizard_open = False
        self._build_ui()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._soft_refresh_header)
        self._timer.start(12000)
        self.refresh_header()
        self.show_page("cameras")

    # -- interfaz -----------------------------------------------------------
    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        main = QHBoxLayout(central)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)

        # ---- Barra lateral ----
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(276)
        sb = QVBoxLayout(sidebar)
        sb.setContentsMargins(16, 20, 16, 16)
        sb.setSpacing(6)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        logo = QLabel()
        logo.setPixmap(make_icon().pixmap(42, 42))
        brand_row.addWidget(logo)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        t1 = QLabel("CCTV Desktop")
        t1.setObjectName("AppTitle")
        t2 = QLabel("SETUP · Administración")
        t2.setObjectName("AppSubtitle")
        brand_text.addWidget(t1)
        brand_text.addWidget(t2)
        brand_row.addLayout(brand_text, 1)
        sb.addLayout(brand_row)
        sb.addSpacing(16)

        sec = QLabel("SECCIONES")
        sec.setObjectName("NavSection")
        sb.addWidget(sec)

        group = QButtonGroup(self)
        group.setExclusive(True)
        for key, title, _sub, cls in PAGES:
            btn = QPushButton(self._nav_text(key, title))
            btn.setProperty("nav", "true")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, k=key: self.show_page(k))
            group.addButton(btn)
            sb.addWidget(btn)
            self.nav_buttons[key] = btn
            page = cls(self.ctx, self)
            self.pages[key] = page
        sb.addStretch(1)

        self.btn_viewer = QPushButton("▶   Abrir CCTV Viewer")
        self.btn_viewer.setProperty("viewer", "true")
        self.btn_viewer.setCursor(Qt.PointingHandCursor)
        self.btn_viewer.clicked.connect(self.open_viewer)
        sb.addWidget(self.btn_viewer)
        sb.addSpacing(6)
        ver = QLabel(f"{APP_NAME} {APP_VERSION}  ·  Agent DVR como motor")
        ver.setObjectName("AppSubtitle")
        ver.setWordWrap(True)
        sb.addWidget(ver)
        main.addWidget(sidebar)

        # ---- Contenido ----
        content = QWidget()
        cv = QVBoxLayout(content)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(0)

        header = QWidget()
        header.setObjectName("HeaderBar")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(26, 20, 26, 10)
        hl.setSpacing(12)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.lbl_page_title = QLabel("")
        self.lbl_page_title.setObjectName("PageTitle")
        self.lbl_page_subtitle = QLabel("")
        self.lbl_page_subtitle.setObjectName("PageSubtitle")
        self.lbl_page_subtitle.setWordWrap(True)
        titles.addWidget(self.lbl_page_title)
        titles.addWidget(self.lbl_page_subtitle)
        hl.addLayout(titles, 1)
        self.header_pill = Pill("Comprobando…", "muted")
        hl.addWidget(self.header_pill, 0, Qt.AlignTop)
        cv.addWidget(header)

        self.toast = QLabel("")
        self.toast.setWordWrap(True)
        self.toast.setVisible(False)
        self.toast.setStyleSheet(
            f"background-color: {theme.SURFACE_2}; border: 1px solid {theme.BORDER}; color: {theme.TEXT}; "
            "border-radius: 8px; padding: 8px 14px; margin: 0 26px;"
        )
        cv.addWidget(self.toast)

        self.stack = QStackedWidget()
        for key, _t, _s, _cls in PAGES:
            self.stack.addWidget(self.pages[key])
        cv.addWidget(self.stack, 1)
        main.addWidget(content, 1)

    @staticmethod
    def _nav_text(key: str, title: str) -> str:
        icons = {"cameras": "▣", "storage": "▤", "recording": "●", "general": "⚙", "status": "◉"}
        return f"  {icons.get(key, '•')}   {title}"

    # -- navegación ---------------------------------------------------------
    def show_page(self, key: str) -> None:
        if key not in self.pages:
            return
        self.current_key = key
        for k, title, sub, _cls in PAGES:
            if k == key:
                self.lbl_page_title.setText(title)
                self.lbl_page_subtitle.setText(sub)
                break
        btn = self.nav_buttons.get(key)
        if btn:
            btn.setChecked(True)
        self.stack.setCurrentWidget(self.pages[key])
        try:
            self.pages[key].on_show()
        except Exception as exc:  # noqa: BLE001
            self.ctx.log(f"Error al actualizar la página {key}: {exc}")
        self.refresh_header()

    # -- cabecera / estado --------------------------------------------------
    def refresh_header(self) -> None:
        try:
            st = self.ctx.status()
        except Exception as exc:  # noqa: BLE001
            self.ctx.log(f"Error al consultar el estado: {exc}")
            self.header_pill.set_state("● Sin conexión", "error")
            return
        if st.get("installed") and st.get("api"):
            self.header_pill.set_state(f"● Agent DVR conectado · v{st.get('version', '?')}", "ok")
        elif st.get("installed"):
            service = st.get("service")
            if service and service.running:
                self.header_pill.set_state("● Agent DVR arrancando…", "warn")
            else:
                self.header_pill.set_state("● Agent DVR detenido", "warn")
        else:
            self.header_pill.set_state("● Agent DVR no detectado", "error")

    def _soft_refresh_header(self) -> None:
        if self._wizard_open:
            return
        if self.isActiveWindow() or True:
            self.refresh_header()

    def on_context_changed(self) -> None:
        self.refresh_header()

    def show_status_message(self, message: str, kind: str = "info") -> None:
        colors = {
            "ok": ("#0e2f29", "#1f7a63", "#a8f5df"),
            "error": ("#3a1620", "#8b2c40", "#ffc2cc"),
            "warn": ("#33280f", "#8a6a1f", "#ffe2a0"),
            "info": ("#0e2a44", "#1e5f8f", "#bfe6ff"),
        }
        bg, border, fg = colors.get(kind, colors["info"])
        self.toast.setStyleSheet(
            f"background-color: {bg}; border: 1px solid {border}; color: {fg}; "
            "border-radius: 8px; padding: 8px 14px; margin: 0 26px;"
        )
        self.toast.setText(message)
        self.toast.setVisible(True)
        QTimer.singleShot(6000, self.toast.hide)

    # -- primera ejecución --------------------------------------------------
    def run_first_run_wizard(self) -> bool:
        from .onboarding import FirstRunWizard

        self._wizard_open = True
        try:
            wiz = FirstRunWizard(self.ctx, self)
            accepted = bool(wiz.exec())
        finally:
            self._wizard_open = False
        if accepted:
            self.ctx.connect()
            self.ctx.sync_cameras_to_config()
            self.refresh_header()
            self.show_page("cameras")
            self.show_status_message(
                "Configuración inicial completada. Pulsa «Abrir CCTV Viewer» para ver tus cámaras.", "ok"
            )
        else:
            self.refresh_header()
        return accepted

    # -- viewer -------------------------------------------------------------
    def _viewer_command(self) -> tuple[list[str], str]:
        exe_name = VIEWER_EXE_NAME + (".exe" if paths.is_windows() else "")
        if getattr(sys, "frozen", False):
            base = Path(sys.executable).resolve().parent
            for cand in (
                base / exe_name,
                base.parent / VIEWER_EXE_NAME / exe_name,
                base.parent / exe_name,
            ):
                if cand.exists():
                    return [str(cand)], str(cand.parent)
            return [str(base / exe_name)], str(base)
        root = Path(__file__).resolve().parents[2]
        return [sys.executable, "-m", "cctv.viewer_app.main"], str(root)

    def open_viewer(self) -> None:
        if not self.ctx.config.is_configured():
            from .widgets import confirm

            if not confirm(
                self,
                "Configuración inicial incompleta",
                "Todavía no has completado la configuración inicial. CCTV Viewer podría pedirte completarla.\n\n"
                "¿Quieres abrirlo de todos modos?",
                ok_text="Abrir de todos modos",
            ):
                return
        cmd, cwd = self._viewer_command()
        if not Path(cmd[0]).exists() and not getattr(sys, "frozen", False):
            error(self, "CCTV Viewer", "No se encuentra CCTV Viewer.")
            return
        try:
            env = os.environ.copy()
            env.setdefault("CCTV_DESKTOP_HOME", str(paths.shared_config_dir()))
            kwargs: dict = {
                "cwd": cwd,
                "env": env,
                "stdin": subprocess.DEVNULL,
                "stdout": subprocess.DEVNULL,
                "stderr": subprocess.DEVNULL,
                "close_fds": True,
            }
            if paths.is_windows():
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(
                    subprocess, "DETACHED_PROCESS", 0
                )
            else:
                kwargs["start_new_session"] = True
            subprocess.Popen(cmd, **kwargs)
            self.ctx.log("CCTV Viewer lanzado desde CCTV Setup")
            self.show_status_message("Abriendo CCTV Viewer…", "info")
        except OSError as exc:
            error(self, "CCTV Viewer", f"No se pudo abrir CCTV Viewer:\n{exc}")

    # -- cierre -------------------------------------------------------------
    def closeEvent(self, event) -> None:  # noqa: N802
        try:
            self.ctx.save_config()
        except Exception:
            pass
        super().closeEvent(event)
