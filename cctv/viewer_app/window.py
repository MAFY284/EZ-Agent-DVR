"""Ventana kiosco de CCTV Viewer basada en Qt WebEngine."""
from __future__ import annotations

import json
import sys
from typing import Optional

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QCursor, QKeySequence, QShortcut
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineScript, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .. import paths
from ..agent import inventory
from ..agent.client import AgentAPIError, AgentClient
from ..agent.service import ServiceManager
from ..ui_icon import make_icon
from . import kiosk
from .startup import ViewerStartupResult, viewer_enabled_camera_ids


class HealthWorker(QThread):
    done = Signal(dict)

    def __init__(self, client: AgentClient, install, config, parent=None):
        super().__init__(parent)
        self.client = client
        self.install = install
        self.config = config

    def run(self) -> None:  # noqa: D401
        res: dict = {"api": False}
        try:
            if not self.client.ping(timeout=2.0):
                self.done.emit(res)
                return
            ids, offline, total = viewer_enabled_camera_ids(self.client, self.install.xml_dir, self.config)
            res = {"api": True, "ids": ids, "offline": offline, "total": total}
        except Exception as exc:  # noqa: BLE001
            res = {"api": False, "error": str(exc)}
        self.done.emit(res)


class RecoveryWorker(QThread):
    done = Signal(bool, str)

    def __init__(self, service: ServiceManager, parent=None):
        super().__init__(parent)
        self.service = service

    def run(self) -> None:  # noqa: D401
        try:
            ok, msg = self.service.ensure_running(timeout=45.0)
        except Exception as exc:  # noqa: BLE001
            ok, msg = False, str(exc)
        self.done.emit(bool(ok), str(msg))


class ViewerWindow(QWidget):
    def __init__(self, startup: ViewerStartupResult):
        super().__init__(None)
        self.config = startup.config
        self.install = startup.install
        self.client = startup.client
        self.service = startup.service
        self.camera_ids: list[int] = list(startup.camera_ids)
        self._initial_offline = len(startup.offline_ids)
        self._last_offline: Optional[int] = None

        self._page_loaded = False
        self._inject_ready = False
        self._api_lost = False
        self._health_inflight = False
        self._recovery_inflight = False
        self._recovery_attempts = 0
        self._reload_pending = False
        self._closing = False
        self._health_worker: Optional[QThread] = None
        self._recovery_worker: Optional[QThread] = None

        self.setWindowTitle("CCTV Viewer")
        self.setWindowIcon(make_icon())
        self.setStyleSheet("background-color: #000;")
        self.setMinimumSize(640, 400)

        self.container = QWidget(self)
        self.container.setStyleSheet("background-color: #000;")
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self.container)

        # --- Perfil persistente de WebEngine ---
        self.profile = QWebEngineProfile("CCTVViewer", self)
        prof_dir = paths.webengine_profile_dir()
        self.profile.setPersistentStoragePath(str(prof_dir / "profile"))
        self.profile.setCachePath(str(prof_dir / "cache"))
        try:
            self.profile.setPersistentCookiesPolicy(
                QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies
            )
        except Exception:
            pass

        # Audio activado desde el primer instante: el reproductor de Agent DVR
        # nace silenciado salvo que autoplayAudio esté activo antes de cargar
        # la página (y el diálogo inicial de idioma puede recargarla).
        try:
            autoplay = QWebEngineScript()
            autoplay.setName("cctv-autoplay-audio")
            autoplay.setSourceCode(kiosk.autoplay_bootstrap_js())
            autoplay.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
            autoplay.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
            autoplay.setRunsOnSubFrames(False)
            self.profile.scripts().insert(autoplay)
        except Exception:
            pass

        self.page = QWebEnginePage(self.profile, self)
        self.page.fullScreenRequested.connect(self._on_fullscreen_requested)
        self.view = QWebEngineView(self.container)
        self.view.setPage(self.page)
        self.view.setContextMenuPolicy(Qt.NoContextMenu)
        self.view.setStyleSheet("background-color:#000; border:none;")
        self.view.setSizePolicy(self.view.sizePolicy().horizontalPolicy(), self.view.sizePolicy().verticalPolicy())
        cl = QVBoxLayout(self.container)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.addWidget(self.view)

        st = self.page.settings()
        for attr_name, value in (
            ("JavascriptEnabled", True),
            ("LocalStorageEnabled", True),
            ("FullScreenSupportEnabled", True),
            ("PlaybackRequiresUserGesture", False),
            ("JavascriptCanOpenWindows", False),
            ("JavascriptCanAccessClipboard", False),
            ("AllowRunningInsecureContent", True),
            ("WebGLEnabled", True),
        ):
            try:
                attr = getattr(QWebEngineSettings.WebAttribute, attr_name)
                st.setAttribute(attr, value)
            except Exception:
                pass

        # --- Superposiciones ---
        self.overlay_status = QLabel(self.container)
        self.overlay_status.setAlignment(Qt.AlignCenter)
        self.overlay_status.setWordWrap(True)
        self.overlay_status.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.overlay_status.hide()

        self.controls = QFrame(self.container)
        self.controls.setObjectName("ViewerControls")
        self.controls.setStyleSheet(
            "#ViewerControls { background-color: rgba(10, 17, 32, 215); border: 1px solid #2b3d5e; border-radius: 12px; }"
            "#ViewerControls QPushButton { background-color: rgba(22, 35, 60, 230); color: #e8eefc; "
            "border: 1px solid #2b3d5e; border-radius: 8px; padding: 7px 12px; font-weight: 600; }"
            "#ViewerControls QPushButton:hover { background-color: #22375c; border-color: #3b82f6; }"
        )
        ctl = QHBoxLayout(self.controls)
        ctl.setContentsMargins(8, 8, 8, 8)
        ctl.setSpacing(8)
        self.btn_fs = QPushButton("⛶  Salir de pantalla completa")
        self.btn_fs.setCursor(Qt.PointingHandCursor)
        self.btn_fs.clicked.connect(self.toggle_fullscreen)
        self.btn_close = QPushButton("✕  Cerrar")
        self.btn_close.setCursor(Qt.PointingHandCursor)
        self.btn_close.clicked.connect(self.close)
        ctl.addWidget(self.btn_fs)
        ctl.addWidget(self.btn_close)
        self.controls.hide()

        self._status_hide_timer = QTimer(self)
        self._status_hide_timer.setSingleShot(True)
        self._status_hide_timer.timeout.connect(self._on_status_hide_timeout)
        self._persistent_status = False

        self._controls_hide_timer = QTimer(self)
        self._controls_hide_timer.setSingleShot(True)
        self._controls_hide_timer.timeout.connect(self._hide_controls)

        # --- Atajos de teclado ---
        self._shortcuts: list[QShortcut] = []
        for seq, fn in (
            ("F11", self.toggle_fullscreen),
            ("Esc", self._on_escape),
            ("Ctrl+Q", self.close),
            ("Ctrl+W", self.close),
        ):
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.ApplicationShortcut)
            sc.activated.connect(fn)
            self._shortcuts.append(sc)

        # --- Temporizadores ---
        self.url = QUrl(self.config.base_url.rstrip("/") + "/?viewIndex=0&playaudio=true")
        self._inject_timer = QTimer(self)
        self._inject_timer.setInterval(1500)
        self._inject_timer.timeout.connect(self._inject_tick)
        self._health_timer = QTimer(self)
        self._health_timer.setInterval(6000)
        self._health_timer.timeout.connect(self._health_tick)
        self._mouse_timer = QTimer(self)
        self._mouse_timer.setInterval(300)
        self._mouse_timer.timeout.connect(self._check_mouse)

        self.view.loadFinished.connect(self._on_load_finished)
        self.view.loadStarted.connect(self._on_load_started)

        self._skip_next_hide = False
        # Estado inicial
        self._apply_fullscreen(bool(self.config.viewer.get("fullscreen", True)), first=True)
        self.view.load(self.url)
        self._inject_timer.start()
        self._health_timer.start()
        self._mouse_timer.start()
        self._show_status("Conectando con las cámaras…", persistent=False, hide_after_ms=5000)

    # -- ventana / pantalla completa ---------------------------------------
    def _apply_fullscreen(self, fullscreen: bool, first: bool = False) -> None:
        if fullscreen:
            self.showFullScreen()
        else:
            if first:
                self.resize(1280, 800)
            self.showNormal()
            self.setWindowTitle("CCTV Viewer")
        self._update_fs_button()
        QTimer.singleShot(0, self._layout_overlays)

    def _update_fs_button(self) -> None:
        self.btn_fs.setText("⛶  Salir de pantalla completa" if self.isFullScreen() else "⛶  Pantalla completa")

    def toggle_fullscreen(self) -> None:
        self._apply_fullscreen(not self.isFullScreen())
        self.controls.show()
        self._controls_hide_timer.start(3000)
        QTimer.singleShot(50, self._layout_overlays)

    def _on_escape(self) -> None:
        if self.isFullScreen():
            self._apply_fullscreen(False)
        else:
            self._flash_controls()

    def _flash_controls(self) -> None:
        self.controls.show()
        self.controls.raise_()
        self._controls_hide_timer.start(3000)

    def _hide_controls(self) -> None:
        if not self.controls.underMouse():
            self.controls.hide()

    def _check_mouse(self) -> None:
        if not self.isVisible() or not self.isActiveWindow():
            return
        pos = self.mapFromGlobal(QCursor.pos())
        w, h = self.width(), self.height()
        # Zona sensible: franja superior derecha; los controles se ocultan solos
        if pos.y() <= 80 and pos.x() >= w - 480:
            if not self.controls.isVisible():
                self.controls.show()
                self.controls.raise_()
                self._layout_overlays()
            self._controls_hide_timer.start(2600)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._layout_overlays()

    def changeEvent(self, event) -> None:  # noqa: N802
        if event.type() == QEvent.WindowStateChange:
            self._update_fs_button()
        super().changeEvent(event)

    def _layout_overlays(self) -> None:
        w, h = self.container.width(), self.container.height()
        if w <= 0 or h <= 0:
            return
        # Estado (arriba al centro)
        sw = min(720, max(260, w - 80))
        self.overlay_status.setFixedWidth(sw)
        self.overlay_status.adjustSize()
        sh = self.overlay_status.height()
        self.overlay_status.move((w - sw) // 2, 20)
        self.overlay_status.raise_()
        # Controles (arriba a la derecha)
        self.controls.adjustSize()
        cw, ch = self.controls.width(), self.controls.height()
        self.controls.move(w - cw - 16, 14)
        self.controls.raise_()

    def _show_status(self, text: str, kind: str = "info", persistent: bool = False, hide_after_ms: int = 3000) -> None:
        palette = {
            "info": ("rgba(10, 22, 40, 225)", "#2b7fb8", "#d6efff"),
            "ok": ("rgba(10, 34, 30, 225)", "#1f8a70", "#b9f7e6"),
            "warn": ("rgba(40, 32, 10, 225)", "#9a7b22", "#ffe8a8"),
            "error": ("rgba(46, 16, 24, 235)", "#a83a52", "#ffd0d8"),
        }
        bg, border, fg = palette.get(kind, palette["info"])
        self.overlay_status.setStyleSheet(
            f"background-color: {bg}; border: 1px solid {border}; color: {fg}; "
            "border-radius: 12px; padding: 10px 18px; font-size: 10.5pt; font-weight: 600;"
        )
        self.overlay_status.setText(text)
        self._persistent_status = persistent
        self.overlay_status.show()
        self.overlay_status.raise_()
        self._layout_overlays()
        self._status_hide_timer.stop()
        if not persistent and hide_after_ms > 0:
            self._status_hide_timer.start(hide_after_ms)

    def _on_status_hide_timeout(self) -> None:
        if not self._persistent_status:
            self.overlay_status.hide()

    def _hide_status(self) -> None:
        self._status_hide_timer.stop()
        self._persistent_status = False
        self.overlay_status.hide()

    # -- navegador integrado ------------------------------------------------
    def _on_load_started(self) -> None:
        self._page_loaded = False
        self._inject_ready = False

    def _on_load_finished(self, ok: bool) -> None:
        if self._closing:
            return
        if not ok:
            self._show_status(
                "No se pudo cargar la interfaz de Agent DVR. Reintentando…", "warn", persistent=True
            )
            if not self._reload_pending:
                self._reload_pending = True
                QTimer.singleShot(4000, self._reload_page)
            return
        self._page_loaded = True
        QTimer.singleShot(250, self._inject_tick)

    def _reload_page(self) -> None:
        self._reload_pending = False
        if self._closing:
            return
        if self._api_lost:
            self._show_status("Reconectando con Agent DVR…", "warn", persistent=True)
            return
        self._page_loaded = False
        self._inject_ready = False
        self.url = QUrl(self.config.base_url.rstrip("/") + "/?viewIndex=0&playaudio=true")
        self.view.load(self.url)

    def _inject_tick(self) -> None:
        if self._closing or not self._page_loaded:
            return
        try:
            self.page.runJavaScript(
                kiosk.install_and_tick_js(self.camera_ids),
                self._on_tick_result,
            )
        except Exception:
            pass

    def _on_tick_result(self, result) -> None:
        if self._closing or result is None:
            return
        modal = "none"
        view = ""
        if isinstance(result, str) and result.startswith("{"):
            try:
                obj = json.loads(result)
                modal = obj.get("modal", "none")
                view = obj.get("view", "")
            except ValueError:
                return
        else:
            return
        if view in ("ok", "updated"):
            if not self._inject_ready:
                self._inject_ready = True
                # Primera vez que la vista está lista: ocultar el aviso de conexión
                if not self._api_lost:
                    offline = self._last_offline if self._last_offline is not None else self._initial_offline
                    self._last_offline = offline if offline is not None else 0
                    if offline and offline > 0:
                        self._show_status(
                            f"{offline} cámara{'s' if offline != 1 else ''} sin conexión. El resto sigue funcionando.",
                            "warn",
                            persistent=False,
                            hide_after_ms=5000,
                        )
                    else:
                        self._hide_status()
            else:
                # Si el aviso de conexión inicial seguía visible y la API está bien, ocultarlo
                if self.overlay_status.isVisible() and not self._persistent_status and "Conectando" in self.overlay_status.text():
                    self._hide_status()

    # -- salud / recuperación automática -----------------------------------
    def _health_tick(self) -> None:
        if self._closing or self._health_inflight or self._api_lost and self._recovery_inflight:
            return
        if self.client is None or self.install is None:
            return
        self._health_inflight = True
        w = HealthWorker(self.client, self.install, self.config, self)
        w.done.connect(self._on_health)
        w.finished.connect(w.deleteLater)
        self._health_worker = w
        w.start()

    def _on_health(self, res: dict) -> None:
        self._health_inflight = False
        if self._closing:
            return
        if res.get("api"):
            self._recovery_attempts = 0
            if self._api_lost:
                self._api_lost = False
                self._show_status("Conexión restablecida. Recargando la vista…", "ok", persistent=False, hide_after_ms=2500)
                self._reload_pending = True
                QTimer.singleShot(600, self._reload_page)
            new_ids = res.get("ids") or []
            if new_ids and new_ids != self.camera_ids:
                self.camera_ids = list(new_ids)
                self._inject_tick()
                self._show_status("Lista de cámaras actualizada.", "info", persistent=False, hide_after_ms=2500)
            offline = len(res.get("offline") or [])
            if self._last_offline is None:
                self._last_offline = offline
            elif offline != self._last_offline:
                self._last_offline = offline
                if offline > 0:
                    self._show_status(
                        f"{offline} cámara{'s' if offline != 1 else ''} sin conexión. El resto sigue funcionando.",
                        "warn",
                        persistent=False,
                        hide_after_ms=4500,
                    )
                else:
                    self._show_status("Todas las cámaras están en línea.", "ok", persistent=False, hide_after_ms=2500)
        else:
            if not self._api_lost:
                self._api_lost = True
                self._recovery_attempts = 0
                self._show_status("⚠ Conexión perdida con Agent DVR. Reintentando…", "error", persistent=True)
            self._start_recovery()

    def _start_recovery(self) -> None:
        if self._closing or self._recovery_inflight or self.service is None:
            return
        if self._recovery_attempts >= 3:
            return
        self._recovery_inflight = True
        w = RecoveryWorker(self.service, self)
        w.done.connect(self._on_recovery_done)
        w.finished.connect(w.deleteLater)
        self._recovery_worker = w
        w.start()

    def _on_recovery_done(self, ok: bool, msg: str) -> None:
        self._recovery_inflight = False
        if self._closing:
            return
        self._recovery_attempts += 1
        if ok:
            self._show_status("Agent DVR está disponible. Recargando la vista…", "ok", persistent=False, hide_after_ms=2500)
            self._api_lost = False
            QTimer.singleShot(800, self._reload_page)
            QTimer.singleShot(2500, self._health_tick)
        else:
            self._show_status(
                "No se pudo iniciar Agent DVR automáticamente. Reintentando…", "error", persistent=True
            )
            if self._recovery_attempts < 3:
                QTimer.singleShot(9000, self._health_tick)

    # -- eventos WebEngine --------------------------------------------------
    def _on_fullscreen_requested(self, request) -> None:
        # La ventana ya controla su propio estado de pantalla completa
        try:
            request.accept()
        except Exception:
            pass

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        QTimer.singleShot(0, self._layout_overlays)
        QTimer.singleShot(50, self._update_fs_button)

    def closeEvent(self, event) -> None:  # noqa: N802
        # Cerrar CCTV Viewer NUNCA detiene el servicio de Agent DVR
        self._closing = True
        for t in (self._inject_timer, self._health_timer, self._mouse_timer, self._status_hide_timer, self._controls_hide_timer):
            try:
                t.stop()
            except Exception:
                pass
        for w, wait_ms in ((self._health_worker, 8000), (self._recovery_worker, 1500)):
            try:
                if w is not None and w.isRunning():
                    if not w.wait(wait_ms):
                        # No bloquear el cierre por una recuperación en curso
                        w.terminate()
                        w.wait(800)
            except Exception:
                pass
        super().closeEvent(event)
