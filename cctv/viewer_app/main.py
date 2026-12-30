"""Punto de entrada de CCTV Viewer.

Doble clic → comprueba configuración → localiza Agent DVR → lo arranca si está
detenido → espera a la API → comprueba cámaras → abre la vista en directo en
pantalla completa.  Si falta la configuración o no hay cámaras, ofrece abrir
CCTV Setup.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QEventLoop, QLockFile, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QLabel,
    QMessageBox,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from .. import paths
from ..appconfig import AppConfig
from ..logging_utils import get_logger, setup_logging
from ..setup_app.theme import apply_theme
from ..ui_icon import make_icon
from ..version import APP_NAME, APP_VERSION, SETUP_EXE_NAME
from .startup import ViewerStartupResult, prepare_viewer
from .window import ViewerWindow

log = get_logger()


class Splash(QWidget):
    def __init__(self):
        super().__init__(None, Qt.SplashScreen | Qt.FramelessWindowHint)
        self.setFixedSize(540, 250)
        self.setStyleSheet(
            "QWidget { background-color: #0b1424; border: 1px solid #2b3d5e; border-radius: 16px; }"
            "QLabel#SplashTitle { font-size: 22pt; font-weight: 800; color: #e8eefc; border: none; background: transparent; }"
            "QLabel#SplashSub { font-size: 10pt; color: #93a4c3; border: none; background: transparent; }"
            "QLabel#SplashStatus { font-size: 10.5pt; color: #cfe6ff; border: none; background: transparent; }"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 24, 28, 22)
        lay.setSpacing(8)
        row = QVBoxLayout()
        title = QLabel("CCTV Viewer")
        title.setObjectName("SplashTitle")
        title.setAlignment(Qt.AlignCenter)
        sub = QLabel("Videovigilancia · Agent DVR")
        sub.setObjectName("SplashSub")
        sub.setAlignment(Qt.AlignCenter)
        lay.addWidget(title)
        lay.addWidget(sub)
        lay.addSpacing(12)
        self.status = QLabel("Iniciando…")
        self.status.setObjectName("SplashStatus")
        self.status.setAlignment(Qt.AlignCenter)
        self.status.setWordWrap(True)
        lay.addWidget(self.status, 1)
        bar = QProgressBar()
        bar.setRange(0, 0)
        bar.setTextVisible(False)
        bar.setFixedHeight(6)
        bar.setStyleSheet(
            "QProgressBar { background-color: #16233c; border: none; border-radius: 3px; }"
            "QProgressBar::chunk { background-color: #2ec4ff; border-radius: 3px; }"
        )
        lay.addWidget(bar)

    def set_status(self, text: str) -> None:
        self.status.setText(text)


class StartupWorker(QThread):
    progress = Signal(str)
    done = Signal(object)

    def run(self) -> None:  # noqa: D401
        try:
            result = prepare_viewer(progress=self.progress.emit)
        except Exception as exc:  # noqa: BLE001
            result = ViewerStartupResult(False, "error", f"Error inesperado al iniciar: {exc}")
        self.done.emit(result)


def _setup_command() -> tuple[list[str], str]:
    exe_name = SETUP_EXE_NAME + (".exe" if paths.is_windows() else "")
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).resolve().parent
        for cand in (
            base / exe_name,
            base.parent / SETUP_EXE_NAME / exe_name,
            base.parent / exe_name,
        ):
            if cand.exists():
                return [str(cand)], str(cand.parent)
        return [str(base / exe_name)], str(base)
    root = Path(__file__).resolve().parents[2]
    return [sys.executable, "-m", "cctv.setup_app.main"], str(root)


def launch_setup() -> bool:
    cmd, cwd = _setup_command()
    if not Path(cmd[0]).exists() and not getattr(sys, "frozen", False):
        return False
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
            kwargs["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
                subprocess, "CREATE_NEW_PROCESS_GROUP", 0
            )
        else:
            kwargs["start_new_session"] = True
        subprocess.Popen(cmd, **kwargs)
        return True
    except OSError:
        return False


def offer_setup(parent: QWidget, title: str, message: str, retry: bool = False) -> str:
    """Muestra un mensaje claro y ofrece abrir CCTV Setup. Devuelve setup|retry|exit."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Warning)
    box.setWindowTitle(title)
    box.setText(message)
    setup_btn = box.addButton("Abrir CCTV Setup", QMessageBox.AcceptRole)
    setup_btn.setProperty("variant", "primary")
    retry_btn = box.addButton("Reintentar", QMessageBox.ActionRole) if retry else None
    exit_btn = box.addButton("Salir", QMessageBox.RejectRole)
    box.setDefaultButton(setup_btn)
    box.exec()
    clicked = box.clickedButton()
    if clicked is setup_btn:
        return "setup"
    if retry_btn is not None and clicked is retry_btn:
        return "retry"
    return "exit"


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    if "--version" in argv:
        print(f"{APP_NAME} Viewer {APP_VERSION}")
        return 0
    setup_logging()
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(argv)
    app.setApplicationName("CCTV Viewer")
    app.setApplicationDisplayName("CCTV Viewer")
    app.setOrganizationName("CCTV Desktop")
    app.setWindowIcon(make_icon())
    apply_theme(app)

    # Evitar duplicar procesos del visor
    lock = QLockFile(str(paths.shared_config_dir() / "viewer.lock"))
    try:
        lock.setStaleLockTime(30000)
    except Exception:
        pass
    if not lock.tryLock(200):
        box = QMessageBox()
        box.setIcon(QMessageBox.Information)
        box.setWindowTitle("CCTV Viewer")
        box.setText("CCTV Viewer ya está abierto en este equipo.")
        ok = box.addButton("Aceptar", QMessageBox.AcceptRole)
        ok.setProperty("variant", "primary")
        box.exec()
        return 0

    try:
        cfg = AppConfig.load()
        if not cfg.is_configured():
            choice = offer_setup(
                None,
                "Configuración inicial",
                "Todavía no se ha completado la configuración inicial de CCTV Desktop "
                "(servidor Agent DVR, almacenamiento y cámaras).\n\n"
                "Abre CCTV Setup para configurarlo; cuando termines podrás abrir CCTV Viewer.",
            )
            if choice == "setup":
                launch_setup()
            return 0

        while True:
            splash = Splash()
            splash.set_status("Iniciando CCTV Viewer…")
            splash.show()
            app.processEvents()

            worker = StartupWorker()
            worker.progress.connect(splash.set_status)
            result_box: dict = {}
            loop = QEventLoop()

            def _done(res) -> None:
                result_box["res"] = res
                loop.quit()

            worker.done.connect(_done)
            worker.start()
            loop.exec()
            worker.wait(2000)
            splash.close()
            splash.deleteLater()

            result: ViewerStartupResult = result_box.get("res") or ViewerStartupResult(
                False, "error", "El arranque no devolvió resultado."
            )
            log.info("Arranque CCTV Viewer: %s (%s)", result.code, result.message)
            if result.ok:
                win = ViewerWindow(result)
                win.show()
                smoke = os.environ.get("CCTV_SMOKE_SCREENSHOT", "")
                if smoke:
                    def _snap() -> None:
                        try:
                            win.grab().save(smoke)
                        except Exception:
                            pass
                        QTimer.singleShot(500, app.quit)

                    QTimer.singleShot(int(os.environ.get("CCTV_SMOKE_DELAY_MS", "12000")), _snap)
                rc = app.exec()
                return rc

            if result.code == "missing_config":
                choice = offer_setup(None, "Configuración inicial", result.message)
                if choice == "setup":
                    launch_setup()
                return 0
            if result.code == "not_installed":
                choice = offer_setup(
                    None,
                    "Agent DVR no encontrado",
                    result.message + "\n\nInstala Agent DVR (AgentDVRSetup.exe) o revisa la ruta de instalación en CCTV Setup.",
                )
                if choice == "setup":
                    launch_setup()
                return 0
            if result.code == "no_cameras":
                choice = offer_setup(
                    None,
                    "No hay cámaras",
                    result.message,
                )
                if choice == "setup":
                    launch_setup()
                return 0
            if result.code == "auth_failed":
                choice = offer_setup(
                    None,
                    "Acceso a la API rechazado",
                    result.message + "\n\nRevisa el usuario y la contraseña de la API en CCTV Setup → Configuración general.",
                )
                if choice == "setup":
                    launch_setup()
                return 0

            # service_failed / error: permitir reintentar
            choice = offer_setup(
                None,
                "No se pudo iniciar Agent DVR",
                result.message,
                retry=True,
            )
            if choice == "retry":
                continue
            if choice == "setup":
                launch_setup()
            return 0
    finally:
        try:
            lock.unlock()
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
