"""Página «Cámaras»: administración de dispositivos mediante la API de Agent DVR."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from ...agent import inventory
from ...agent.bridge import BridgeError
from ...agent.client import AgentAPIError
from ...agent.rtsp import onvif_probe, redact_url, rtsp_probe
from .. import theme
from ..camera_dialog import CameraDialog
from ..widgets import Banner, Card, StatCard, confirm, flat_button, label, run_task
from .base import BasePage


class CamerasPage(BasePage):
    def __init__(self, ctx, main_window=None):
        super().__init__(ctx, main_window)
        self._rows: list[dict] = []
        self._build_ui()

    # -- interfaz -----------------------------------------------------------
    def _build_ui(self) -> None:
        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.stat_total = StatCard("Cámaras configuradas", "0", "Dispositivos en Agent DVR", theme.ACCENT)
        self.stat_online = StatCard("En línea", "0", "Transmitiendo ahora", theme.OK)
        self.stat_rec = StatCard("Grabando", "0", "Grabación activa en este momento", theme.PURPLE)
        self.stat_off = StatCard("Desconectadas", "0", "Activadas pero sin conexión", theme.DANGER)
        for s in (self.stat_total, self.stat_online, self.stat_rec, self.stat_off):
            stats.addWidget(s)
        self.root.addLayout(stats)

        self.banner = Banner("", "info")
        self.root.addWidget(self.banner)

        card = Card("Listado de cámaras", "Selecciona una cámara para editarla, probarla o eliminarla. Doble clic para editar.")
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.btn_add = flat_button("＋  Agregar cámara", "primary")
        self.btn_add.clicked.connect(self._add)
        self.btn_edit = flat_button("Editar")
        self.btn_edit.clicked.connect(self._edit)
        self.btn_test = flat_button("Probar conexión")
        self.btn_test.clicked.connect(self._test)
        self.btn_toggle = flat_button("Activar / Desactivar")
        self.btn_toggle.clicked.connect(self._toggle)
        self.btn_delete = flat_button("Eliminar", "danger")
        self.btn_delete.clicked.connect(self._delete)
        toolbar.addWidget(self.btn_add)
        toolbar.addWidget(self.btn_edit)
        toolbar.addWidget(self.btn_test)
        toolbar.addWidget(self.btn_toggle)
        toolbar.addWidget(self.btn_delete)
        toolbar.addStretch(1)
        self.btn_sync_view = flat_button("Sincronizar vista de Agent DVR", "", "Hace que la vista 0 de Agent DVR muestre las cámaras activadas. Reinicia el servicio.")
        self.btn_sync_view.clicked.connect(self._sync_view)
        self.btn_refresh = flat_button("⟳  Actualizar", "ghost")
        self.btn_refresh.clicked.connect(self.refresh)
        toolbar.addWidget(self.btn_sync_view)
        toolbar.addWidget(self.btn_refresh)
        card.add_layout(toolbar)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Cámara", "ID", "Estado", "Grabación", "Resolución", "Dirección"]
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.setMinimumHeight(320)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(5, QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.table.itemDoubleClicked.connect(lambda _item: self._edit())
        card.add(self.table)
        self.root.addWidget(card, 1)

        hint = label(
            "Las cámaras se guardan directamente en Agent DVR. CCTV Viewer muestra automáticamente todas las cámaras activadas, "
            "aunque no estén en la vista guardada de Agent DVR.",
            muted=True,
            wrap=True,
        )
        self.root.addWidget(hint)

    # -- datos --------------------------------------------------------------
    def selected_oid(self) -> Optional[int]:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            return None
        item = self.table.item(rows[0].row(), 0)
        if item is None:
            return None
        val = item.data(Qt.UserRole)
        try:
            return int(val) if val is not None else None
        except (TypeError, ValueError):
            return None

    def _update_buttons(self) -> None:
        oid = self.selected_oid()
        has = oid is not None
        for b in (self.btn_edit, self.btn_test, self.btn_toggle, self.btn_delete):
            b.setEnabled(has)

    def refresh(self) -> None:
        keep = self.selected_oid()
        self.table.setRowCount(0)
        self._rows = []
        if self.ctx.install is None or self.ctx.client is None:
            self.banner.show_message(
                "No se encontró una instalación de Agent DVR en este equipo. Instálalo y pulsa «Actualizar».",
                "warn",
            )
            self._set_stats([])
            self._update_buttons()
            return
        try:
            rows = inventory.cameras_view(self.ctx.client, self.ctx.install.xml_dir, self.ctx.overlay_infos())
            self.ctx.sync_cameras_to_config()
            self.banner.setVisible(False)
        except AgentAPIError as exc:
            self._set_stats([])
            self.banner.show_message(
                f"No se puede consultar Agent DVR: {exc.message}. Comprueba el servicio en «Estado del sistema».",
                "error",
            )
            self._update_buttons()
            return
        self._rows = rows
        self.table.setRowCount(len(rows))
        for r, cam in enumerate(rows):
            oid = int(cam["oid"])
            active = bool(cam.get("active", True))
            online = bool(cam.get("online"))
            connecting = bool(cam.get("connecting"))
            err = cam.get("error") or ""
            if not active:
                status, color = "Desactivada", theme.MUTED
            elif online:
                status, color = "En línea", theme.OK
            elif connecting:
                status, color = "Conectando…", theme.WARN
            elif err:
                status, color = "Error", theme.DANGER
            else:
                status, color = "Desconectada", theme.DANGER
            mode = cam.get("mode", "manual")
            mode_txt = {"constant": "Continua 24/7", "detect": "Por movimiento", "manual": "Manual"}.get(mode, "Manual")
            if cam.get("recording"):
                mode_txt = "● " + mode_txt + " (grabando)"
            else:
                mode_txt = "○ " + mode_txt
            res = ""
            if cam.get("width") and cam.get("height") and int(cam.get("width")) > 0:
                res = f"{cam['width']}×{cam['height']}"
            vals = [
                str(cam.get("name") or f"Cámara {oid}"),
                str(oid),
                "● " + status,
                mode_txt,
                res or "—",
                str(cam.get("display_url") or "—"),
            ]
            for c, text in enumerate(vals):
                it = QTableWidgetItem(text)
                if c == 0:
                    it.setData(Qt.UserRole, oid)
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                if c == 2:
                    it.setForeground(QColor(color))
                elif c == 3:
                    it.setForeground(QColor(theme.PURPLE if cam.get("recording") else theme.MUTED))
                elif c == 5:
                    it.setForeground(QColor(theme.MUTED))
                    it.setToolTip(text)
                if c == 0 and err:
                    it.setToolTip(f"Error: {err}")
                self.table.setItem(r, c, it)
        self._set_stats(rows)
        # restaurar selección
        if keep is not None:
            for r in range(self.table.rowCount()):
                it = self.table.item(r, 0)
                if it and it.data(Qt.UserRole) == keep:
                    self.table.selectRow(r)
                    break
        self._update_buttons()

    def _set_stats(self, rows: list[dict]) -> None:
        total = len(rows)
        online = sum(1 for c in rows if c.get("online") and c.get("active", True))
        recording = sum(1 for c in rows if c.get("recording"))
        offline = sum(1 for c in rows if c.get("active", True) and not c.get("online") and not c.get("connecting"))
        self.stat_total.set_value(str(total), "Dispositivos en Agent DVR")
        self.stat_online.set_value(str(online), "Transmitiendo ahora")
        self.stat_rec.set_value(str(recording), "Grabación activa en este momento")
        self.stat_off.set_value(str(offline), "Activadas pero sin conexión")

    # -- acciones -----------------------------------------------------------
    def _add(self) -> None:
        if self.ctx.install is None:
            self.banner.show_message("Instala Agent DVR antes de agregar cámaras.", "warn")
            return
        dlg = CameraDialog(self.ctx, None, self)
        if dlg.exec():
            self.banner.show_message("Cámara agregada correctamente a Agent DVR.", "ok")
            self.refresh()

    def _edit(self) -> None:
        oid = self.selected_oid()
        if oid is None:
            return
        dlg = CameraDialog(self.ctx, oid, self)
        if dlg.exec():
            self.banner.show_message("Cambios guardados en Agent DVR.", "ok")
            self.refresh()

    def _test(self) -> None:
        oid = self.selected_oid()
        if oid is None:
            return
        info = self.ctx.camera_info(oid)
        if info is None:
            self.banner.show_message("No se pudieron leer los datos locales de la cámara.", "warn")
            return
        if info.source_kind == "onvif":
            target = info.videosourcestring
            if not target:
                self.banner.show_message("La cámara ONVIF no tiene una dirección guardada para probar.", "warn")
                return

            def work():
                return onvif_probe(target, info.login, info.password, timeout=5.0)

        else:
            url = info.main_url
            if not url:
                self.banner.show_message(
                    "Esta cámara no tiene una URL RTSP configurada (por ejemplo, una cámara virtual o desactivada).", "warn"
                )
                return

            def work():
                return rtsp_probe(url, info.login, info.password, timeout=5.0)

        self.btn_test.setEnabled(False)
        self.banner.show_message(f"Probando conexión con «{info.name}»…", "info")

        def ok(res) -> None:
            self.btn_test.setEnabled(True)
            good, msg = res
            self.banner.show_message(("✔ " if good else "✖ ") + f"{info.name}: {msg}", "ok" if good else "error")

        def err(msg: str) -> None:
            self.btn_test.setEnabled(True)
            self.banner.show_message("✖ " + msg, "error")

        run_task(self, work, ok, err, busy_text=f"Probando conexión con {info.name}…")

    def _toggle(self) -> None:
        oid = self.selected_oid()
        if oid is None:
            return
        info = self.ctx.camera_info(oid)
        if info is None:
            return
        turn_on = not info.active
        action = "activar" if turn_on else "desactivar"

        def work():
            if turn_on:
                self.ctx.client.switch_on(oid)
            else:
                self.ctx.client.switch_off(oid)
            return turn_on

        def ok(on: bool) -> None:
            self.ctx.sync_cameras_to_config()
            self.ctx.log(f"Cámara {info.name} {'activada' if on else 'desactivada'}")
            self.banner.show_message(
                f"Cámara «{info.name}» {'activada' if on else 'desactivada'}.", "ok"
            )
            self.refresh()

        def err(msg: str) -> None:
            self.banner.show_message(f"No se pudo {action} la cámara: {msg}", "error")

        run_task(self, work, ok, err, busy_text=f"Actualizando estado de {info.name}…")

    def _delete(self) -> None:
        oid = self.selected_oid()
        if oid is None:
            return
        info = self.ctx.camera_info(oid)
        name = info.name if info else f"Cámara {oid}"
        if not confirm(
            self,
            "Eliminar cámara",
            f"¿Eliminar la cámara «{name}» de Agent DVR?\n\n"
            "Agent DVR dejará de mostrarla y de grabarla. Esta acción no se puede deshacer desde CCTV Setup "
            "(las grabaciones ya guardadas en disco no se borran).",
            ok_text="Eliminar cámara",
            cancel_text="Cancelar",
            danger=True,
        ):
            return

        def work():
            self.ctx.client.delete_object(oid, ot=2)
            return oid

        def ok(_oid) -> None:
            self.ctx.drop_camera_overlay(oid)
            self.ctx.sync_cameras_to_config()
            self.ctx.config.recording.get("devices", {}).pop(str(oid), None)
            self.ctx.save_config()
            self.ctx.log(f"Cámara eliminada: {name} (oid {oid})")
            self.banner.show_message(f"Cámara «{name}» eliminada de Agent DVR.", "ok")
            self.refresh()

        def err(msg: str) -> None:
            self.banner.show_message(f"No se pudo eliminar la cámara: {msg}", "error")

        run_task(self, work, ok, err, busy_text=f"Eliminando {name} de Agent DVR…")

    def _sync_view(self) -> None:
        if self.ctx.bridge is None or self.ctx.install is None:
            return
        if not confirm(
            self,
            "Sincronizar vista de Agent DVR",
            "Se guardará en Agent DVR la vista 0 con todas las cámaras activadas.\n\n"
            "Para modificar la configuración interna de Agent DVR es necesario detenerlo y volver a iniciarlo "
            "(unos segundos). Se creará una copia de seguridad antes del cambio.\n\n"
            "CCTV Viewer no necesita este paso: siempre muestra las cámaras activadas automáticamente.",
            ok_text="Sincronizar",
        ):
            return
        ids = self.ctx.config.enabled_camera_ids()

        def work():
            return self.ctx.bridge.sync_default_view(camera_ids=ids)

        def ok(res) -> None:
            if res.changed:
                self.banner.show_message(
                    "Vista de Agent DVR sincronizada: " + "; ".join(res.changed), "ok"
                )
                self.ctx.log("Vista 0 de Agent DVR sincronizada")
            else:
                self.banner.show_message("La vista de Agent DVR ya estaba sincronizada.", "info")
            self.refresh()

        def err(msg: str) -> None:
            self.banner.show_message(f"No se pudo sincronizar la vista: {msg}", "error")

        self.btn_sync_view.setEnabled(False)

        def ok_wrap(res) -> None:
            self.btn_sync_view.setEnabled(True)
            ok(res)

        def err_wrap(msg: str) -> None:
            self.btn_sync_view.setEnabled(True)
            err(msg)

        run_task(self, work, ok_wrap, err_wrap, busy_text="Deteniendo Agent DVR, guardando la vista y reiniciando…")
