"""Asistente de primera ejecución de CCTV Setup (3 pasos)."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import paths
from ..agent import inventory
from ..agent.client import AgentAPIError
from ..appconfig import RETENTION_OPTIONS_DAYS
from . import theme
from .camera_dialog import CameraDialog
from .widgets import Banner, Card, FieldRow, flat_button, label, run_task


class FirstRunWizard(QDialog):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.step = 0
        self.new_storage_path: Optional[str] = None
        self._storage_info: dict = {}
        self._finished = False
        self.setWindowTitle("CCTV Desktop · Configuración inicial")
        self.setModal(True)
        self.resize(780, 640)
        self._build_ui()
        self._load_storage_info()
        self._show_step(0)
        self._refresh_agent_state()
        self._refresh_camera_list()

    # -- interfaz -----------------------------------------------------------
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 20, 24, 18)
        outer.setSpacing(12)

        self.lbl_step = QLabel("PASO 1 DE 3")
        self.lbl_step.setStyleSheet(f"color: {theme.ACCENT}; font-size: 8.5pt; font-weight: 700; letter-spacing: 1px;")
        outer.addWidget(self.lbl_step)
        self.lbl_title = QLabel("Bienvenido a CCTV Desktop")
        self.lbl_title.setObjectName("PageTitle")
        outer.addWidget(self.lbl_title)
        self.lbl_subtitle = QLabel("")
        self.lbl_subtitle.setObjectName("PageSubtitle")
        self.lbl_subtitle.setWordWrap(True)
        outer.addWidget(self.lbl_subtitle)

        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        self.stack.addWidget(self._page_server())
        self.stack.addWidget(self._page_storage())
        self.stack.addWidget(self._page_cameras())

        footer = QHBoxLayout()
        self.btn_exit = flat_button("Salir", "ghost")
        self.btn_exit.clicked.connect(self.reject)
        footer.addWidget(self.btn_exit)
        footer.addStretch(1)
        self.btn_back = flat_button("Atrás")
        self.btn_back.clicked.connect(self._back)
        self.btn_next = flat_button("Continuar", "primary")
        self.btn_next.setMinimumWidth(190)
        self.btn_next.clicked.connect(self._next)
        footer.addWidget(self.btn_back)
        footer.addWidget(self.btn_next)
        outer.addLayout(footer)

    def _page_server(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        card = Card(
            "Paso 1 · Servidor Agent DVR",
            "CCTV Desktop utiliza Agent DVR como motor de grabación y visualización. No duplica la instalación ni crea otro servidor.",
        )
        self.banner_server = Banner("", "info")
        card.add(self.banner_server)
        self.lbl_server_install = QLabel("—")
        self.lbl_server_install.setObjectName("Mono")
        self.lbl_server_install.setWordWrap(True)
        self.lbl_server_install.setTextInteractionFlags(Qt.TextSelectableByMouse)
        card.add(FieldRow("Instalación detectada", self.lbl_server_install))
        self.lbl_server_state = label("Comprobando…", wrap=True)
        card.add(FieldRow("Estado", self.lbl_server_state))
        row = QHBoxLayout()
        self.btn_server_detect = flat_button("Detectar de nuevo")
        self.btn_server_detect.clicked.connect(self._detect_server)
        self.btn_server_start = flat_button("Iniciar Agent DVR", "success")
        self.btn_server_start.clicked.connect(self._start_server)
        self.btn_server_test = flat_button("Probar conexión")
        self.btn_server_test.clicked.connect(self._refresh_agent_state)
        row.addWidget(self.btn_server_detect)
        row.addWidget(self.btn_server_start)
        row.addWidget(self.btn_server_test)
        row.addStretch(1)
        card.add_layout(row)
        card.add(
            label(
                "Requisito: Agent DVR debe estar instalado (instalador AgentDVRSetup.exe) y su API local accesible. "
                "Si el servicio está detenido, pulsa «Iniciar Agent DVR».",
                muted=True,
                wrap=True,
            )
        )
        lay.addWidget(card)
        lay.addStretch(1)
        return w

    def _page_storage(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        card = Card(
            "Paso 2 · Almacenamiento y retención",
            "Puedes aceptar la ubicación detectada o elegir otra carpeta. Las grabaciones existentes no se pierden.",
        )
        self.lbl_cur_path = QLabel("—")
        self.lbl_cur_path.setObjectName("Mono")
        self.lbl_cur_path.setWordWrap(True)
        self.lbl_cur_path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        card.add(FieldRow("Ubicación actual", self.lbl_cur_path))
        row = QHBoxLayout()
        self.btn_choose_storage = flat_button("Elegir otra carpeta…")
        self.btn_choose_storage.clicked.connect(self._choose_storage)
        self.lbl_new_path = label("Se mantiene la ubicación actual", muted=True, wrap=True)
        row.addWidget(self.btn_choose_storage)
        row.addWidget(self.lbl_new_path, 1)
        card.add_layout(row)
        self.cb_retention = QComboBox()
        self.cb_retention.addItem("Desactivada (no borrar automáticamente)", "off")
        for d in RETENTION_OPTIONS_DAYS:
            self.cb_retention.addItem(f"{d} día{'s' if d != 1 else ''}", str(d))
        self.cb_retention.addItem("Personalizado…", "custom")
        self.cb_retention.currentIndexChanged.connect(self._retention_changed)
        card.add(FieldRow("Conservar grabaciones durante", self.cb_retention))
        self.sp_custom = QSpinBox()
        self.sp_custom.setRange(1, 3650)
        self.sp_custom.setValue(14)
        self.sp_custom.setSuffix(" días")
        self.sp_custom_row = FieldRow("Días personalizados", self.sp_custom)
        card.add(self.sp_custom_row)
        self.sp_max_gb = QDoubleSpinBox()
        self.sp_max_gb.setRange(0, 200000)
        self.sp_max_gb.setDecimals(1)
        self.sp_max_gb.setSingleStep(5)
        self.sp_max_gb.setSuffix(" GB")
        self.sp_max_gb.setSpecialValueText("Sin límite de tamaño")
        card.add(
            FieldRow(
                "Límite máximo de almacenamiento",
                self.sp_max_gb,
                "Agent DVR eliminará las grabaciones más antiguas cuando se supere la antigüedad o el tamaño indicados.",
            )
        )
        card.add(
            label(
                "Si cambias la ubicación o la retención, al finalizar el asistente Agent DVR se detendrá unos segundos, "
                "se creará una copia de seguridad y se moverán las grabaciones existentes a la nueva carpeta.",
                muted=True,
                wrap=True,
            )
        )
        lay.addWidget(card)
        lay.addStretch(1)
        return w

    def _page_cameras(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        card = Card(
            "Paso 3 · Cámaras",
            "Estas son las cámaras que Agent DVR tiene configuradas. Puedes agregar más ahora o más tarde desde CCTV Setup.",
        )
        self.list_cams = QListWidget()
        self.list_cams.setMinimumHeight(190)
        card.add(self.list_cams)
        row = QHBoxLayout()
        self.btn_add_cam = flat_button("＋  Agregar cámara…", "primary")
        self.btn_add_cam.clicked.connect(self._add_camera)
        self.btn_refresh_cams = flat_button("⟳  Actualizar")
        self.btn_refresh_cams.clicked.connect(self._refresh_camera_list)
        row.addWidget(self.btn_add_cam)
        row.addWidget(self.btn_refresh_cams)
        row.addStretch(1)
        card.add_layout(row)
        self.banner_cams = Banner("", "info")
        card.add(self.banner_cams)
        card.add(
            label(
                "Al finalizar se guardará la configuración compartida y se abrirá CCTV Setup. "
                "Desde allí podrás ajustar grabación, retención y otras opciones, y abrir CCTV Viewer.",
                muted=True,
                wrap=True,
            )
        )
        lay.addWidget(card)
        lay.addStretch(1)
        return w

    # -- navegación ---------------------------------------------------------
    def _show_step(self, step: int) -> None:
        self.step = max(0, min(2, step))
        self.stack.setCurrentIndex(self.step)
        self.lbl_step.setText(f"PASO {self.step + 1} DE 3")
        self.btn_back.setVisible(self.step > 0)
        if self.step == 0:
            self.lbl_title.setText("Bienvenido a CCTV Desktop")
            self.lbl_subtitle.setText(
                "Vamos a preparar el sistema en tres pasos: servidor, almacenamiento y cámaras. "
                "CCTV Desktop se apoya en Agent DVR y no lo modifica internamente."
            )
            self.btn_next.setText("Continuar")
        elif self.step == 1:
            self.lbl_title.setText("Almacenamiento y retención")
            self.lbl_subtitle.setText(
                "Elige dónde guardar las grabaciones y cuánto tiempo conservarlas. Agent DVR aplicará la retención automáticamente."
            )
            self.btn_next.setText("Continuar")
        else:
            self.lbl_title.setText("Cámaras configuradas")
            self.lbl_subtitle.setText(
                "Comprueba tus cámaras y agrega las que necesites. CCTV Viewer mostrará automáticamente todas las cámaras activadas."
            )
            self.btn_next.setText("Finalizar y guardar")
        self._update_next_enabled()

    def _update_next_enabled(self) -> None:
        if self.step == 0:
            ok = self.ctx.install is not None and self.ctx.api_online()
            self.btn_next.setEnabled(bool(ok) and not self._finished)
        else:
            self.btn_next.setEnabled(not self._finished)

    def _back(self) -> None:
        if self.step > 0:
            self._show_step(self.step - 1)

    def _next(self) -> None:
        if self._finished:
            return
        if self.step == 0:
            if not (self.ctx.install and self.ctx.api_online()):
                self._refresh_agent_state()
                return
            self._show_step(1)
        elif self.step == 1:
            self._show_step(2)
            self._refresh_camera_list()
        else:
            self._finish()

    # -- paso 1 -------------------------------------------------------------
    def _refresh_agent_state(self) -> None:
        self.ctx.connect()
        inst = self.ctx.install
        if inst is None:
            self.lbl_server_install.setText("No detectado")
            self.banner_server.show_message(
                "No se encontró Agent DVR en este equipo. Instálalo con AgentDVRSetup.exe y pulsa «Detectar de nuevo».",
                "error",
            )
            self.lbl_server_state.setText("● Agent DVR no instalado")
            self.btn_server_start.setEnabled(False)
            self._update_next_enabled()
            return
        self.lbl_server_install.setText(str(inst.install_dir))
        self.btn_server_start.setEnabled(True)
        if self.ctx.api_online():
            try:
                st = self.ctx.client.get_status()
                ver = st.get("version", "?")
                armed = "armado" if st.get("armed") else "desarmado"
                self.lbl_server_state.setText(f"● Agent DVR v{ver} en ejecución ({armed}) · puerto {inst.port}")
                self.banner_server.show_message("Conexión correcta con Agent DVR.", "ok")
            except AgentAPIError as exc:
                self.lbl_server_state.setText("● API con errores")
                self.banner_server.show_message(str(exc), "error")
        else:
            self.lbl_server_state.setText("○ Agent DVR instalado pero su API no responde (servicio detenido)")
            self.banner_server.show_message(
                "Agent DVR está instalado pero no responde. Pulsa «Iniciar Agent DVR» para arrancar el servicio.",
                "warn",
            )
        self._update_next_enabled()

    def _detect_server(self) -> None:
        self._refresh_agent_state()

    def _start_server(self) -> None:
        if self.ctx.service is None:
            return
        self.banner_server.show_message("Iniciando Agent DVR…", "info")
        self.btn_server_start.setEnabled(False)

        def work():
            return self.ctx.service.ensure_running(timeout=45)

        def done(res) -> None:
            ok, msg = res
            self.btn_server_start.setEnabled(True)
            self._refresh_agent_state()
            if not ok:
                self.banner_server.show_message("✖ " + msg, "error")

        def err(msg: str) -> None:
            self.btn_server_start.setEnabled(True)
            self.banner_server.show_message("✖ " + msg, "error")
            self._update_next_enabled()

        run_task(self, work, done, err, busy_text="Iniciando Agent DVR…")

    # -- paso 2 -------------------------------------------------------------
    def _load_storage_info(self) -> None:
        directory_id = int(self.ctx.config.storage.get("directory_id") or 0)
        try:
            info = inventory.storage_info(self.ctx.client, self.ctx.install.xml_dir if self.ctx.install else None, directory_id)
        except Exception:  # noqa: BLE001
            info = {"path": "", "management": False, "max_age_hours": 0, "max_size_mb": 0}
        self._storage_info = info
        self.lbl_cur_path.setText(info.get("path") or "—")
        enabled = bool(info.get("management"))
        hours = float(info.get("max_age_hours") or 0)
        size_mb = float(info.get("max_size_mb") or 0)
        days = hours / 24.0 if hours > 0 else 7.0
        idx = 0
        if enabled and days > 0:
            found = False
            for i in range(self.cb_retention.count()):
                key = self.cb_retention.itemData(i)
                if key.isdigit() and abs(float(key) - days) < 0.01:
                    idx = i
                    found = True
                    break
            if not found:
                idx = self.cb_retention.count() - 1
                self.sp_custom.setValue(max(1, int(round(days))))
        elif enabled:
            idx = self.cb_retention.count() - 1
            self.sp_custom.setValue(1)
        first_run = not bool(self.ctx.config.is_configured())
        if not enabled:
            # En la primera ejecución proponemos 7 días (el usuario puede cambiarlo o desactivarlo)
            idx = 3 if (first_run and self.cb_retention.count() > 3) else 0
            self.sp_max_gb.setValue(0)
        else:
            self.sp_max_gb.setValue(max(0.0, size_mb / 1024.0))
        self.cb_retention.blockSignals(True)
        self.cb_retention.setCurrentIndex(max(0, idx))
        self.cb_retention.blockSignals(False)
        self._retention_changed()

    def _retention_changed(self) -> None:
        self.sp_custom_row.setVisible(self.cb_retention.currentData() == "custom")

    def _choose_storage(self) -> None:
        current = self.new_storage_path or self._storage_info.get("path") or ""
        start = current if current and Path(current).exists() else str(Path.home())
        chosen = QFileDialog.getExistingDirectory(self, "Seleccionar carpeta para las grabaciones", start, QFileDialog.ShowDirsOnly)
        if not chosen:
            return
        chosen = os.path.normpath(chosen)
        try:
            Path(chosen).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.lbl_new_path.setText(f"No se puede usar esa carpeta: {exc}")
            return
        old = os.path.normpath(self._storage_info.get("path") or "")
        if old and os.path.normpath(chosen) == old:
            self.new_storage_path = None
            self.lbl_new_path.setText("Se mantiene la ubicación actual")
        else:
            self.new_storage_path = chosen
            self.lbl_new_path.setText(f"Nueva ubicación: {chosen}" + (os.sep if not chosen.endswith(os.sep) else ""))

    # -- paso 3 -------------------------------------------------------------
    def _refresh_camera_list(self) -> None:
        self.list_cams.clear()
        if self.ctx.install is None or self.ctx.client is None:
            self.banner_cams.show_message("Agent DVR no está disponible.", "warn")
            return
        try:
            rows = inventory.cameras_view(self.ctx.client, self.ctx.install.xml_dir, self.ctx.overlay_infos())
            self.banner_cams.setVisible(False)
        except AgentAPIError as exc:
            self.banner_cams.show_message(f"No se pueden consultar las cámaras: {exc.message}", "error")
            return
        if not rows:
            self.banner_cams.show_message(
                "Todavía no hay cámaras configuradas. Pulsa «Agregar cámara…» para añadir la primera.", "warn"
            )
            return
        for cam in rows:
            active = bool(cam.get("active", True))
            online = bool(cam.get("online"))
            state = "Desactivada" if not active else ("En línea" if online else "Sin conexión")
            text = f"{cam.get('name')}  ·  ID {cam.get('oid')}  ·  {state}  ·  {cam.get('display_url') or '—'}"
            it = QListWidgetItem(text)
            it.setForeground(
                Qt.GlobalColor.gray if not active else (Qt.GlobalColor.green if online else Qt.GlobalColor.red)
            )
            self.list_cams.addItem(it)

    def _add_camera(self) -> None:
        if not self.ctx.api_online():
            self.banner_cams.show_message("Agent DVR no responde; no se pueden agregar cámaras ahora.", "error")
            return
        dlg = CameraDialog(self.ctx, None, self)
        if dlg.exec():
            self.banner_cams.show_message("Cámara agregada. Puedes agregar otra o finalizar.", "ok")
            self._refresh_camera_list()

    # -- finalizar ----------------------------------------------------------
    def _finish(self) -> None:
        cfg = self.ctx.config
        directory_id = int(self._storage_info.get("id", cfg.storage.get("directory_id") or 0))
        key = self.cb_retention.currentData()
        if key == "off":
            enable = False
            days = 0
        elif key == "custom":
            enable = True
            days = int(self.sp_custom.value())
        else:
            enable = True
            days = int(key)
        max_gb = float(self.sp_max_gb.value())
        cur_enabled = bool(self._storage_info.get("management"))
        cur_hours = float(self._storage_info.get("max_age_hours") or 0)
        cur_mb = float(self._storage_info.get("max_size_mb") or 0)
        new_path = self.new_storage_path
        path_changed = bool(new_path and os.path.normpath(new_path) != os.path.normpath(self._storage_info.get("path") or ""))
        retention_changed = enable != cur_enabled or (
            enable and (abs(days * 24 - cur_hours) > 0.01 or abs(max_gb * 1024 - cur_mb) > 0.01)
        )
        if enable and days <= 0 and max_gb <= 0:
            enable = False

        def finalize() -> None:
            # Guardar preferencias en la configuración compartida
            st = cfg.storage
            st["directory_id"] = directory_id
            st["path"] = (new_path + (os.sep if new_path and not new_path.endswith(os.sep) else "")) if new_path else (self._storage_info.get("path") or st.get("path") or "")
            st["management_enabled"] = enable
            if enable:
                st["retention_days"] = int(days) if 0 < days <= 30 else (st.get("retention_days") or 7)
                if key == "custom":
                    st["custom_days"] = int(days)
            st["max_size_gb"] = max_gb
            cfg.mark_configured()
            self.ctx.save_config()
            self.ctx.sync_cameras_to_config()
            self.ctx.check_backup_on_version_change()
            self.ctx.log("Configuración inicial completada")
            self._finished = True
            self.accept()

        if (path_changed or retention_changed) and self.ctx.bridge is not None:
            entry = (new_path + (os.sep if new_path and not new_path.endswith(os.sep) else "")) if path_changed else None
            kwargs = dict(
                directory_id=directory_id,
                entry=entry,
                enable_management=enable,
                max_age_hours=float(days * 24) if enable else 0,
                max_size_mb=float(max_gb * 1024) if enable else 0,
                migrate=path_changed,
            )
            self.btn_next.setEnabled(False)
            self.btn_add_cam.setEnabled(False)

            def work():
                return self.ctx.bridge.update_storage(**kwargs)

            def ok(res) -> None:
                finalize()

            def err(msg: str) -> None:
                self.btn_next.setEnabled(True)
                self.btn_add_cam.setEnabled(True)
                self.banner_cams.show_message("✖ No se pudo aplicar el almacenamiento: " + msg, "error")

            run_task(
                self,
                work,
                ok,
                err,
                busy_text="Aplicando almacenamiento y retención: deteniendo Agent DVR, moviendo grabaciones y reiniciando…",
            )
        else:
            finalize()
