"""Página «Configuración general»: servidor, acceso API, visor y copias de seguridad."""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ... import autostart, paths, updater
from ...agent.bridge import BridgeError
from ...agent.client import AgentAPIError
from ...version import APP_NAME, APP_VERSION
from ..widgets import Banner, Card, FieldRow, PasswordEdit, confirm, flat_button, info as info_dialog, label, make_scroll_page, run_task
from .base import BasePage


class GeneralPage(BasePage):
    def __init__(self, ctx, main_window=None):
        super().__init__(ctx, main_window)
        self._update_info: updater.UpdateInfo | None = None
        self._update_checked = False
        self._update_checking = False
        self._updating = False
        self._build_ui()

    def on_show(self) -> None:
        super().on_show()
        if not self._update_checked and not self._update_checking:
            self._update_checking = True
            QTimer.singleShot(350, lambda: self._check_updates(silent=True))

    def _build_ui(self) -> None:
        scroll, _inner, self.col = make_scroll_page()
        self.root.addWidget(scroll)

        self.banner = Banner("", "info")
        self.col.addWidget(self.banner)

        # ---------------- Servidor Agent DVR ----------------
        srv = Card("Servidor Agent DVR", "Instalación detectada, puerto de la API y estado del servicio.")
        self.lbl_install = QLabel("—")
        self.lbl_install.setObjectName("Mono")
        self.lbl_install.setWordWrap(True)
        self.lbl_install.setTextInteractionFlags(Qt.TextSelectableByMouse)
        srv.add(FieldRow("Carpeta de instalación", self.lbl_install))
        self.lbl_version = label("—", muted=True, wrap=True)
        srv.add(self.lbl_version)

        conn_row = QHBoxLayout()
        conn_row.setSpacing(10)
        self.ed_host = QLineEdit()
        self.ed_host.setPlaceholderText("127.0.0.1")
        self.ed_host.setFixedWidth(180)
        self.sp_port = QSpinBox()
        self.sp_port.setRange(1, 65535)
        self.sp_port.setFixedWidth(110)
        conn_row.addWidget(QLabel("Host"))
        conn_row.addWidget(self.ed_host)
        conn_row.addSpacing(12)
        conn_row.addWidget(QLabel("Puerto"))
        conn_row.addWidget(self.sp_port)
        conn_row.addStretch(1)
        w = QWidget()
        w.setLayout(conn_row)
        srv.add(FieldRow("Dirección de la API", w, "Normalmente 127.0.0.1 y el puerto detectado automáticamente (8090 por defecto)."))
        row = QHBoxLayout()
        self.btn_detect = flat_button("Detectar automáticamente")
        self.btn_detect.clicked.connect(self._detect)
        self.btn_save_conn = flat_button("Guardar conexión", "primary")
        self.btn_save_conn.clicked.connect(self._save_connection)
        self.btn_test = flat_button("Probar conexión")
        self.btn_test.clicked.connect(self._test_connection)
        row.addWidget(self.btn_detect)
        row.addWidget(self.btn_save_conn)
        row.addWidget(self.btn_test)
        row.addStretch(1)
        srv.add_layout(row)
        self.col.addWidget(srv)

        # ---------------- Acceso API ----------------
        api = Card(
            "Acceso a la API (opcional)",
            "Sólo es necesario si has activado «Proteger API» en Agent DVR o usas usuarios locales.",
        )
        self.ed_api_user = QLineEdit()
        self.ed_api_user.setPlaceholderText("Usuario administrador de Agent DVR")
        api.add(FieldRow("Usuario de la API", self.ed_api_user))
        self.ed_api_pwd = PasswordEdit("Contraseña de la API")
        api.add(FieldRow("Contraseña de la API", self.ed_api_pwd))
        self.lbl_api_hint = label("", muted=True, wrap=True)
        api.add(self.lbl_api_hint)
        row = QHBoxLayout()
        self.btn_save_api = flat_button("Guardar y probar", "primary")
        self.btn_save_api.clicked.connect(self._save_api)
        row.addWidget(self.btn_save_api)
        row.addStretch(1)
        api.add_layout(row)
        self.col.addWidget(api)

        # ---------------- Vídeo y audio ----------------
        video = Card(
            "Reproducción de vídeo",
            "Decodificador que usa Agent DVR para las cámaras. Si la imagen en directo parpadea o muestra destellos verdes, "
            "selecciona CPU (software).",
        )
        self.cmb_decoder = QComboBox()
        self.cmb_decoder.addItem("Automático — mantener el valor actual de Agent DVR", "auto")
        self.cmb_decoder.addItem("GPU — aceleración por hardware (predeterminado de Agent DVR)", "gpu")
        self.cmb_decoder.addItem("CPU — decodificación por software (recomendado si hay parpadeo o pantalla verde)", "cpu")
        video.add(FieldRow("Decodificador de las cámaras", self.cmb_decoder))
        self.lbl_decoder_current = label("", muted=True, wrap=True)
        video.add(self.lbl_decoder_current)
        video.add(
            label(
                "Aplicar GPU o CPU detiene Agent DVR unos segundos, crea una copia de seguridad de su configuración, "
                "cambia únicamente el decodificador de las cámaras y lo reinicia. No modifica grabaciones, códecs de "
                "grabación ni el resto de ajustes. «Automático» no toca la configuración de Agent DVR. El audio de "
                "CCTV Viewer se inicia siempre activado.",
                muted=True,
                wrap=True,
            )
        )
        row = QHBoxLayout()
        self.btn_apply_decoder = flat_button("Guardar y aplicar decodificador", "primary")
        self.btn_apply_decoder.clicked.connect(self._apply_decoder)
        row.addWidget(self.btn_apply_decoder)
        row.addStretch(1)
        video.add_layout(row)
        self.col.addWidget(video)

        # ---------------- CCTV Viewer ----------------
        viewer = Card("CCTV Viewer", "Preferencias de la aplicación de visualización diaria.")
        self.chk_fullscreen = QCheckBox("Abrir CCTV Viewer a pantalla completa")
        viewer.add(self.chk_fullscreen)
        self.chk_autostart = QCheckBox("Iniciar CCTV Viewer automáticamente al iniciar sesión en el equipo")
        viewer.add(self.chk_autostart)
        viewer.add(
            label(
                "CCTV Viewer arranca Agent DVR si está detenido, espera a que la API responda, comprueba las cámaras y abre "
                "la vista en directo de Agent DVR en una ventana dedicada sin barras del navegador ni controles de configuración. "
                "Al cerrar CCTV Viewer, Agent DVR sigue funcionando.",
                muted=True,
                wrap=True,
            )
        )
        row = QHBoxLayout()
        self.btn_save_viewer = flat_button("Guardar preferencias del visor", "primary")
        self.btn_save_viewer.clicked.connect(self._save_viewer)
        self.btn_open_viewer = flat_button("Abrir CCTV Viewer ahora")
        self.btn_open_viewer.clicked.connect(self._open_viewer)
        row.addWidget(self.btn_save_viewer)
        row.addWidget(self.btn_open_viewer)
        row.addStretch(1)
        viewer.add_layout(row)
        self.col.addWidget(viewer)

        # ---------------- Actualizaciones ----------------
        upd = Card(
            "Actualizaciones",
            f"Comprueba si hay una versión más reciente publicada en GitHub ({updater.GITHUB_REPO}) y actualiza la aplicación.",
        )
        self.lbl_update = label("", muted=True, wrap=True)
        upd.add(self.lbl_update)
        self.update_banner = Banner("", "info")
        upd.add(self.update_banner)
        row = QHBoxLayout()
        self.btn_check_updates = flat_button("Buscar actualizaciones")
        self.btn_check_updates.clicked.connect(lambda: self._check_updates(silent=False))
        self.btn_apply_update = flat_button("Actualizar", "success")
        self.btn_apply_update.setEnabled(False)
        self.btn_apply_update.clicked.connect(self._apply_update)
        self.btn_open_releases = flat_button("Abrir releases en GitHub")
        self.btn_open_releases.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(f"{updater.GITHUB_URL}/releases")))
        row.addWidget(self.btn_check_updates)
        row.addWidget(self.btn_apply_update)
        row.addWidget(self.btn_open_releases)
        row.addStretch(1)
        upd.add_layout(row)
        self.col.addWidget(upd)

        # ---------------- Copias de seguridad ----------------
        bk = Card(
            "Copias de seguridad de Agent DVR",
            "Se crea una copia automática antes de cada cambio de configuración y al detectar una actualización de Agent DVR. "
            "Las copias contienen las credenciales de las cámaras: se guardan en una carpeta privada del usuario.",
        )
        self.table_backups = QTableWidget(0, 4)
        self.table_backups.setHorizontalHeaderLabels(["Fecha", "Motivo", "Archivo", "Tamaño"])
        self.table_backups.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table_backups.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table_backups.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table_backups.verticalHeader().setVisible(False)
        self.table_backups.verticalHeader().setDefaultSectionSize(34)
        self.table_backups.setMinimumHeight(170)
        hh = self.table_backups.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        bk.add(self.table_backups)
        row = QHBoxLayout()
        self.btn_backup = flat_button("Crear copia de seguridad ahora", "primary")
        self.btn_backup.clicked.connect(self._backup_now)
        self.btn_restore = flat_button("Restaurar copia seleccionada", "danger")
        self.btn_restore.clicked.connect(self._restore_selected)
        self.btn_open_backups = flat_button("Abrir carpeta de copias")
        self.btn_open_backups.clicked.connect(self._open_backup_folder)
        row.addWidget(self.btn_backup)
        row.addWidget(self.btn_restore)
        row.addWidget(self.btn_open_backups)
        row.addStretch(1)
        bk.add_layout(row)
        self.col.addWidget(bk)

        # ---------------- Aplicación ----------------
        appc = Card("Aplicación", f"{APP_NAME} {APP_VERSION} · configuración compartida entre CCTV Setup y CCTV Viewer.")
        self.lbl_config_path = QLabel("—")
        self.lbl_config_path.setObjectName("Mono")
        self.lbl_config_path.setWordWrap(True)
        self.lbl_config_path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        appc.add(FieldRow("Configuración compartida", self.lbl_config_path))
        self.lbl_log_path = QLabel("—")
        self.lbl_log_path.setObjectName("Mono")
        self.lbl_log_path.setWordWrap(True)
        self.lbl_log_path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        appc.add(FieldRow("Registro de la aplicación", self.lbl_log_path))
        row = QHBoxLayout()
        self.btn_open_config = flat_button("Abrir carpeta de configuración")
        self.btn_open_config.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.shared_config_dir()))))
        row.addWidget(self.btn_open_config)
        row.addStretch(1)
        appc.add_layout(row)
        self.col.addWidget(appc)
        self.col.addStretch(1)

    # -- datos --------------------------------------------------------------
    def refresh(self) -> None:
        cfg = self.ctx.config
        inst = self.ctx.install
        self.lbl_install.setText(str(inst.install_dir) if inst else "Agent DVR no detectado")
        if inst:
            self.lbl_version.setText(f"Servicio: {inst.service_name or '—'} · Plataforma: {paths.platform_label()} · XML: {inst.xml_dir}")
        self.ed_host.setText(str(cfg.agent.get("host") or "127.0.0.1"))
        self.sp_port.setValue(int(cfg.port or 8090))
        self.ed_api_user.setText(cfg.api_username)
        self.ed_api_pwd.setText(cfg.api_password)
        if cfg.api_username:
            self.lbl_api_hint.setText("Las credenciales se guardan cifradas (DPAPI en Windows, Fernet en Linux/macOS) y nunca se escriben en claro.")
        else:
            self.lbl_api_hint.setText("Si Agent DVR no tiene contraseña de API (valor predeterminado en red local), deja estos campos vacíos.")
        self.chk_fullscreen.setChecked(bool(cfg.viewer.get("fullscreen", True)))
        self.chk_autostart.setChecked(autostart.is_autostart_enabled())
        dec_mode = str(cfg.video.get("decoder") or "auto")
        dec_idx = self.cmb_decoder.findData(dec_mode)
        if dec_idx < 0:
            dec_idx = self.cmb_decoder.findData("auto")
        self.cmb_decoder.setCurrentIndex(dec_idx)
        self._refresh_decoder_status()
        self.lbl_config_path.setText(str(paths.config_file()))
        self.lbl_log_path.setText(str(paths.app_log_file()))
        modo = "ejecutable empaquetado (ZIP de release)" if getattr(sys, "frozen", False) else "código fuente (git pull)"
        self.lbl_update.setText(
            f"Versión instalada: v{APP_VERSION}  ·  Modo: {modo}  ·  Repositorio: {updater.GITHUB_URL}"
        )
        self._refresh_backups()

    # -- actualizaciones ----------------------------------------------------
    def _check_updates(self, silent: bool = False) -> None:
        if self._updating or self._update_checking:
            return
        self._update_checking = True
        self.btn_check_updates.setEnabled(False)
        if not silent:
            self.update_banner.show_message("Buscando actualizaciones en GitHub…", "info")

        def work():
            return updater.check_for_update()

        def ok(info: updater.UpdateInfo) -> None:
            self._update_checking = False
            self._update_checked = True
            self._update_info = info
            self.btn_check_updates.setEnabled(True)
            self.btn_apply_update.setEnabled(False)
            if info.error:
                kind = "warn" if not silent else "info"
                self.update_banner.show_message(info.error, kind)
                if getattr(sys, "frozen", False) and info.available and not info.asset_url:
                    self.btn_apply_update.setText(f"Ver v{info.latest} en GitHub")
                    self.btn_apply_update.setEnabled(True)
                return
            if info.available:
                self.update_banner.show_message(
                    f"Hay una nueva versión disponible: v{info.latest} (instalada: v{APP_VERSION})."
                    + (f" · Archivo: {info.asset_name}" if info.asset_name else ""),
                    "ok",
                )
                if not getattr(sys, "frozen", False):
                    self.btn_apply_update.setText(f"Actualizar a v{info.latest} (git pull)")
                    self.btn_apply_update.setEnabled(True)
                elif info.asset_url:
                    self.btn_apply_update.setText(f"Actualizar a v{info.latest}")
                    self.btn_apply_update.setEnabled(True)
            else:
                self.update_banner.show_message(
                    f"Ya tienes la última versión disponible (v{APP_VERSION}).", "info"
                )

        def err(msg: str) -> None:
            self._update_checking = False
            self.btn_check_updates.setEnabled(True)
            self.update_banner.show_message("No se pudo comprobar si hay actualizaciones: " + msg, "warn")

        run_task(self, work, ok, err, busy_text=None if silent else "Consultando la última versión en GitHub…")

    def _apply_update(self) -> None:
        info = self._update_info
        if info is None or self._updating:
            return
        if info.available and not info.asset_url and getattr(sys, "frozen", False):
            QDesktopServices.openUrl(QUrl(info.html_url or f"{updater.GITHUB_URL}/releases"))
            return
        frozen = bool(getattr(sys, "frozen", False))
        if frozen:
            text = (
                f"Se descargará e instalará la versión v{info.latest} desde GitHub.\n\n"
                "La aplicación se cerrará, se sustituirán los archivos del programa (CCTV Setup y CCTV Viewer) "
                "y se volverá a abrir automáticamente. Tu configuración, tus cámaras y tus grabaciones no se tocan."
            )
        else:
            text = (
                f"Se actualizará el código fuente a la versión v{info.latest} con «git pull --ff-only» en el repositorio local.\n\n"
                "Después de la actualización, cierra y vuelve a abrir CCTV Setup y CCTV Viewer."
            )
        if not confirm(self, "Actualizar CCTV Desktop", text, ok_text="Actualizar ahora"):
            return
        self._updating = True
        self.btn_check_updates.setEnabled(False)
        self.btn_apply_update.setEnabled(False)
        self.update_banner.show_message("Descargando e instalando la actualización…", "info")

        def work():
            if frozen:
                zip_path = updater.download_update(info)
                updater.schedule_update_from_zip(zip_path)
                return True, f"Actualización v{info.latest} descargada. La aplicación se reiniciará automáticamente."
            return updater.update_from_git()

        def ok(res) -> None:
            self._updating = False
            if frozen:
                good, msg = res
            else:
                good, msg = res
            if not good:
                self.btn_check_updates.setEnabled(True)
                self.update_banner.show_message("✖ " + msg, "error")
                return
            self.ctx.log(f"Actualización iniciada: {msg}")
            if frozen:
                self.update_banner.show_message(msg + " Cerrando CCTV Setup…", "ok")
                self.btn_open_releases.setEnabled(False)
                QTimer.singleShot(900, self._quit_for_update)
            else:
                self.update_banner.show_message("✔ " + msg, "ok")
                self.btn_check_updates.setEnabled(True)

        def err(msg: str) -> None:
            self._updating = False
            self.btn_check_updates.setEnabled(True)
            self.btn_apply_update.setEnabled(bool(self._update_info and self._update_info.available))
            self.update_banner.show_message("✖ No se pudo actualizar: " + msg, "error")

        run_task(self, work, ok, err, busy_text="Descargando la actualización desde GitHub…")

    def _quit_for_update(self) -> None:
        from PySide6.QtWidgets import QApplication

        if self.main_window is not None:
            try:
                self.main_window.close()
            except Exception:
                pass
        QApplication.instance().quit()

    def _refresh_backups(self) -> None:
        self.table_backups.setRowCount(0)
        if self.ctx.bridge is None:
            self.btn_restore.setEnabled(False)
            return
        backups = self.ctx.bridge.list_backups()
        self.table_backups.setRowCount(len(backups))
        for r, b in enumerate(backups):
            dt = datetime.fromtimestamp(b["mtime"]).strftime("%d/%m/%Y %H:%M:%S")
            vals = [dt, b.get("reason") or "—", b["name"], paths.human_bytes(b["size"])]
            for c, text in enumerate(vals):
                it = QTableWidgetItem(str(text))
                if c == 2:
                    it.setData(Qt.UserRole, b["path"])
                    it.setToolTip(b["path"])
                self.table_backups.setItem(r, c, it)
        if backups:
            self.table_backups.selectRow(0)
        self.btn_restore.setEnabled(bool(backups))

    # -- acciones: servidor ------------------------------------------------
    def _detect(self) -> None:
        inst = self.ctx.connect()
        self.ctx.log("Detección de Agent DVR ejecutada")
        self.refresh()
        if inst:
            self.banner.show_message(f"Agent DVR detectado en {inst.install_dir} (puerto {inst.port}).", "ok")
        else:
            self.banner.show_message(
                "No se encontró Agent DVR. Instálalo con AgentDVRSetup.exe y vuelve a pulsar «Detectar automáticamente».",
                "error",
            )
        self._notify_global()

    def _save_connection(self) -> None:
        host = self.ed_host.text().strip() or "127.0.0.1"
        port = int(self.sp_port.value())
        cfg = self.ctx.config
        cfg.agent["host"] = host
        cfg.agent["port"] = port
        cfg.agent["base_url"] = f"http://{host}:{port}"
        cfg.save()
        self.ctx.rebuild_services()
        self.ctx.log(f"Conexión configurada: http://{host}:{port}")
        self._test_connection(after_save=True)

    def _test_connection(self, after_save: bool = False) -> None:
        if self.ctx.client is None:
            self.banner.show_message("Configura primero la instalación de Agent DVR.", "warn")
            return
        self.banner.show_message("Comprobando conexión con Agent DVR…", "info")

        def work():
            st = self.ctx.client.get_status()
            return str(st.get("version") or "?"), bool(st.get("armed"))

        def ok(res) -> None:
            version, armed = res
            prefix = "Conexión guardada. " if after_save else ""
            self.banner.show_message(
                f"✔ {prefix}Conexión correcta con Agent DVR v{version} ({'armado' if armed else 'desarmado'}).",
                "ok",
            )
            self.ctx.log(f"Conexión correcta con Agent DVR v{version}")
            self.refresh()

        def err(msg: str) -> None:
            hint = " Comprueba el puerto y que el servicio esté iniciado; si activaste «Proteger API», revisa las credenciales de la API."
            self.banner.show_message("✖ " + msg + hint, "error")

        run_task(self, work, ok, err)

    def _notify_global(self) -> None:
        if self.main_window is not None and hasattr(self.main_window, "on_context_changed"):
            self.main_window.on_context_changed()

    # -- acciones: API -----------------------------------------------------
    def _save_api(self) -> None:
        cfg = self.ctx.config
        cfg.api_username = self.ed_api_user.text().strip()
        cfg.api_password = self.ed_api_pwd.text()
        cfg.save()
        self.ctx.rebuild_services()
        if not cfg.api_username:
            self.banner.show_message("Credenciales de API borradas. Se usará acceso local sin autenticación.", "ok")
            self.refresh()
            self._notify_global()
            return
        self.banner.show_message("Guardando credenciales y probando acceso…", "info")

        def work():
            st = self.ctx.client.get_status()
            return str(st.get("version") or "?")

        def ok(version: str) -> None:
            self.ctx.log("Credenciales de API guardadas y verificadas")
            self.banner.show_message(f"✔ Credenciales guardadas y verificadas con Agent DVR v{version}.", "ok")
            self.refresh()
            self._notify_global()

        def err(msg: str) -> None:
            self.banner.show_message(
                "✖ No se pudo verificar el acceso a la API: " + msg + ". Revisa usuario y contraseña (deben ser de una cuenta administradora de Agent DVR).",
                "error",
            )

        run_task(self, work, ok, err)

    # -- acciones: decodificador -------------------------------------------
    def _refresh_decoder_status(self) -> None:
        if self.ctx.bridge is None:
            self.lbl_decoder_current.setText("Agent DVR no detectado: no se puede leer el decodificador actual.")
            self.btn_apply_decoder.setEnabled(False)
            return
        self.btn_apply_decoder.setEnabled(True)
        infos = self.ctx.bridge.video_decoder_info()
        if not infos:
            self.lbl_decoder_current.setText(
                "No se pudo leer la configuración de cámaras de Agent DVR (objects.json)."
            )
            return
        labels = {"GPU": "GPU (hardware)", "CPU": "CPU (software)", "VLC": "VLC", "NONE": "Ninguno"}
        parts = []
        for info in infos:
            dec = info.get("decoder") or "sin definir"
            pretty = labels.get(dec.upper(), dec)
            mark = "" if info.get("active", True) else " (desactivada)"
            parts.append(f"{info.get('name')}: {pretty}{mark}")
        self.lbl_decoder_current.setText("Valor actual en Agent DVR: " + " · ".join(parts) + ".")

    def _apply_decoder(self) -> None:
        mode = str(self.cmb_decoder.currentData() or "auto")
        cfg = self.ctx.config
        if self.ctx.bridge is None:
            self.banner.show_message("Agent DVR no está instalado.", "warn")
            return
        if mode == "auto":
            cfg.video["decoder"] = "auto"
            cfg.save()
            self.ctx.log("Decodificador de vídeo en modo automático (sin cambios en Agent DVR)")
            self.banner.show_message(
                "Decodificador en modo automático: no se ha modificado la configuración de Agent DVR.", "ok"
            )
            self.refresh()
            return
        pretty = "GPU (hardware)" if mode == "gpu" else "CPU (software)"
        if not confirm(
            self,
            "Cambiar decodificador de vídeo",
            f"Se aplicará el decodificador {pretty} a todas las cámaras de Agent DVR.\n\n"
            "Agent DVR se detendrá unos segundos, se creará una copia de seguridad automática de su configuración "
            "y se reiniciará para aplicar el cambio. No se modifican grabaciones, códecs de grabación ni otros ajustes.\n\n"
            "¿Continuar?",
            ok_text="Aplicar y reiniciar",
        ):
            return

        def work():
            return self.ctx.bridge.update_video_decoder(mode)

        def ok(res) -> None:
            cfg.video["decoder"] = mode
            cfg.save()
            detail = ""
            if getattr(res, "changed", None):
                detail = " (" + "; ".join(res.changed) + ")"
            self.ctx.log(f"Decodificador de vídeo aplicado: {pretty}{detail}")
            self.banner.show_message(f"✔ {res.message}: {pretty}.", "ok")
            self.refresh()
            self._notify_global()

        def err(msg: str) -> None:
            self.banner.show_message("✖ " + msg, "error")
            self.refresh()

        run_task(
            self,
            work,
            ok,
            err,
            busy_text="Aplicando decodificador y reiniciando Agent DVR…",
        )

    # -- acciones: visor ---------------------------------------------------
    def _save_viewer(self) -> None:
        cfg = self.ctx.config
        cfg.viewer["fullscreen"] = bool(self.chk_fullscreen.isChecked())
        cfg.save()
        want = bool(self.chk_autostart.isChecked())
        if want != autostart.is_autostart_enabled():
            ok, msg = autostart.set_autostart(want)
            if not ok:
                self.banner.show_message("✖ " + msg, "error")
                self.refresh()
                return
            cfg.viewer["autostart"] = want
            cfg.save()
        self.ctx.log("Preferencias del visor guardadas")
        self.banner.show_message("Preferencias de CCTV Viewer guardadas.", "ok")
        self.refresh()

    def _open_viewer(self) -> None:
        if self.main_window is not None and hasattr(self.main_window, "open_viewer"):
            self.main_window.open_viewer()

    # -- acciones: copias --------------------------------------------------
    def _open_backup_folder(self) -> None:
        d = paths.backup_dir()
        d.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(d)))

    def _backup_now(self) -> None:
        if self.ctx.bridge is None:
            self.banner.show_message("Agent DVR no está instalado.", "warn")
            return

        def work():
            return self.ctx.bridge.backup("manual")

        def ok(path) -> None:
            self.ctx.log(f"Copia de seguridad creada: {path}")
            self.banner.show_message(f"Copia de seguridad creada: {Path(path).name}", "ok")
            self.refresh()

        def err(msg: str) -> None:
            self.banner.show_message("✖ " + msg, "error")

        run_task(self, work, ok, err, busy_text="Creando copia de seguridad de la configuración de Agent DVR…")

    def _restore_selected(self) -> None:
        rows = self.table_backups.selectionModel().selectedRows()
        if not rows or self.ctx.bridge is None:
            return
        item = self.table_backups.item(rows[0].row(), 2)
        if item is None:
            return
        path = item.data(Qt.UserRole)
        if not confirm(
            self,
            "Restaurar copia de seguridad",
            f"¿Restaurar la configuración de Agent DVR desde «{Path(path).name}»?\n\n"
            "Se sobrescribirán las cámaras, el almacenamiento y las vistas actuales de Agent DVR con los de la copia. "
            "Antes de restaurar se creará una copia del estado actual. Agent DVR se detendrá y reiniciará.",
            ok_text="Restaurar",
            cancel_text="Cancelar",
            danger=True,
        ):
            return

        def work():
            return self.ctx.bridge.restore_backup(path)

        def ok(res) -> None:
            self.ctx.log(f"Configuración restaurada desde {Path(path).name}")
            self.ctx.connect()
            self.banner.show_message("✔ " + res.message, "ok")
            self.refresh()
            self._notify_global()

        def err(msg: str) -> None:
            self.banner.show_message("✖ " + msg, "error")
            self.refresh()

        self.btn_restore.setEnabled(False)

        def ok_wrap(res) -> None:
            self.btn_restore.setEnabled(True)
            ok(res)

        def err_wrap(msg: str) -> None:
            self.btn_restore.setEnabled(True)
            err(msg)

        run_task(self, work, ok_wrap, err_wrap, busy_text="Restaurando la configuración y reiniciando Agent DVR…")
