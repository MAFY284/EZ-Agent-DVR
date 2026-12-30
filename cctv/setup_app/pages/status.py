"""Página «Estado del sistema»: diagnóstico, servicio, recursos y actividad."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QPlainTextEdit,
    QProgressBar,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ... import paths
from ...agent import inventory
from ...agent.client import AgentAPIError
from .. import theme
from ..widgets import Banner, Card, FieldRow, StatCard, confirm, flat_button, label, make_scroll_page, run_task
from .base import BasePage


class StatusPage(BasePage):
    def __init__(self, ctx, main_window=None):
        super().__init__(ctx, main_window)
        self._running = False
        self._build_ui()

    def _build_ui(self) -> None:
        scroll, _inner, self.col = make_scroll_page()
        self.root.addWidget(scroll)

        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.stat_agent = StatCard("Agent DVR", "—", "Versión detectada", theme.ACCENT)
        self.stat_service = StatCard("Servicio", "—", "Estado del servicio", theme.OK)
        self.stat_cams = StatCard("Cámaras en línea", "—", "Activadas / total", theme.PURPLE)
        self.stat_recordings = StatCard("Grabaciones", "—", "Total y tamaño (últimas 500)", theme.WARN)
        for s in (self.stat_agent, self.stat_service, self.stat_cams, self.stat_recordings):
            stats.addWidget(s)
        self.col.addLayout(stats)

        self.banner = Banner("", "info")
        self.col.addWidget(self.banner)

        # --- servicio ---
        svc = Card("Servicio Agent DVR", "Iniciar o detener el servicio interrumpe el visionado y las grabaciones hasta que vuelva a estar activo.")
        self.lbl_service = label("—", wrap=True)
        svc.add(FieldRow("Estado", self.lbl_service))
        self.lbl_service_name = label("—", wrap=True)
        svc.add(FieldRow("Servicio / método", self.lbl_service_name))
        self.lbl_install = label("—", muted=True, wrap=True)
        self.lbl_install.setTextInteractionFlags(Qt.TextSelectableByMouse)
        svc.add(FieldRow("Instalación", self.lbl_install))
        self.lbl_network = label("—", muted=True, wrap=True)
        svc.add(FieldRow("API local", self.lbl_network))
        row = QHBoxLayout()
        self.btn_refresh = flat_button("⟳  Actualizar estado", "primary")
        self.btn_refresh.clicked.connect(self.refresh)
        self.btn_start = flat_button("Iniciar servicio", "success")
        self.btn_start.clicked.connect(self._start_service)
        self.btn_stop = flat_button("Detener servicio", "danger")
        self.btn_stop.clicked.connect(self._stop_service)
        self.btn_restart = flat_button("Reiniciar servicio")
        self.btn_restart.clicked.connect(self._restart_service)
        row.addWidget(self.btn_refresh)
        row.addWidget(self.btn_start)
        row.addWidget(self.btn_stop)
        row.addWidget(self.btn_restart)
        row.addStretch(1)
        svc.add_layout(row)
        row_b = QHBoxLayout()
        self.btn_run_mgmt = flat_button("Ejecutar gestión de almacenamiento")
        self.btn_run_mgmt.clicked.connect(self._run_storage_mgmt)
        self.btn_backup = flat_button("Crear copia de seguridad")
        self.btn_backup.clicked.connect(self._backup)
        row_b.addWidget(self.btn_run_mgmt)
        row_b.addWidget(self.btn_backup)
        row_b.addStretch(1)
        svc.add_layout(row_b)
        self.col.addWidget(svc)

        # --- recursos ---
        res = Card("Recursos del sistema", "Datos en tiempo real de Agent DVR (getSystemStats).")
        cpu_row = QHBoxLayout()
        cpu_row.addWidget(label("CPU", muted=True))
        self.bar_cpu = QProgressBar()
        self.bar_cpu.setRange(0, 100)
        self.bar_cpu.setFormat("%p % usado")
        cpu_row.addWidget(self.bar_cpu, 1)
        cpu_wrap = QWidget()
        cpu_wrap.setLayout(cpu_row)
        self.cpu_row = FieldRow("Procesador", cpu_wrap)
        res.add(self.cpu_row)
        ram_row = QHBoxLayout()
        ram_row.addWidget(label("RAM", muted=True))
        self.bar_ram = QProgressBar()
        self.bar_ram.setRange(0, 100)
        self.bar_ram.setFormat("%p % usado")
        ram_row.addWidget(self.bar_ram, 1)
        ram_wrap = QWidget()
        ram_wrap.setLayout(ram_row)
        res.add(FieldRow("Memoria", ram_wrap))
        self.lbl_stats = label("—", muted=True, wrap=True)
        res.add(self.lbl_stats)
        self.col.addWidget(res)

        # --- cámaras ---
        cams = Card("Estado de las cámaras", "Información en vivo de cada dispositivo (API de Agent DVR).")
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Cámara", "ID", "Activada", "En línea", "Grabando", "Resolución", "Error"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.setMinimumHeight(150)
        self.table.setMaximumHeight(260)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        for c in (1, 2, 3, 4, 5):
            hh.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(6, QHeaderView.Stretch)
        cams.add(self.table)
        self.col.addWidget(cams)

        # --- actividad ---
        act = Card("Actividad reciente de CCTV Setup")
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(140)
        self.log_view.setMaximumHeight(220)
        self.log_view.setPlaceholderText("Aquí aparecerán las acciones realizadas desde CCTV Setup.")
        act.add(self.log_view)
        self.col.addWidget(act)
        self.col.addStretch(1)

    # -- datos --------------------------------------------------------------
    def refresh(self) -> None:
        ctx = self.ctx
        st = ctx.status()
        service = st.get("service")
        self._running = bool(service and service.running)
        # Tarjetas
        if st.get("installed"):
            self.stat_agent.set_value(f"v{st['version']}" if st.get("api") else "—", "API accesible" if st.get("api") else "API no responde")
        else:
            self.stat_agent.set_value("No instalado", "Agent DVR no detectado")
        if service:
            self.stat_service.set_value("Activo" if service.running else "Detenido", service.detail or service.service_name)
        else:
            self.stat_service.set_value("—", "Sin servicio")
        # Servicio
        if service:
            self.lbl_service.setText(("● En ejecución" if service.running else "○ Detenido") + f" — {service.detail or ''}")
            self.lbl_service_name.setText(f"{service.service_name or '—'} · {service.method}")
            if service.running and service.api_reachable:
                self.stat_service.value.setStyleSheet(f"color: {theme.OK};")
            elif service.running:
                self.stat_service.value.setStyleSheet(f"color: {theme.WARN};")
            else:
                self.stat_service.value.setStyleSheet(f"color: {theme.DANGER};")
        else:
            self.lbl_service.setText("—")
            self.lbl_service_name.setText("—")
        if ctx.install:
            self.lbl_install.setText(f"{ctx.install.install_dir}  ·  XML: {ctx.install.xml_dir}")
            self.lbl_network.setText(f"{ctx.config.base_url}  ·  configuración: {paths.config_file()}")
        else:
            self.lbl_install.setText("Agent DVR no detectado")
            self.lbl_network.setText(ctx.config.base_url)
        self.btn_start.setEnabled(bool(ctx.service) and not self._running)
        self.btn_stop.setEnabled(bool(ctx.service) and self._running)
        self.btn_restart.setEnabled(bool(ctx.service))
        self.btn_run_mgmt.setEnabled(bool(ctx.client) and bool(st.get("api")))
        self.btn_backup.setEnabled(bool(ctx.bridge))

        # Recursos
        stats = None
        if st.get("api") and ctx.client:
            try:
                stats = ctx.client.get_system_stats()
            except AgentAPIError:
                stats = None
        if stats:
            cpup = int(stats.get("cpup") or 0)
            ramp = int(stats.get("ramp") or 0)
            self.bar_cpu.setValue(max(0, min(100, cpup)))
            self.bar_ram.setValue(max(0, min(100, ramp)))
            txt = (
                f"CPU: {stats.get('cpu_used', '—')}  ·  RAM en uso: {stats.get('ramu', '—')} ({stats.get('ram_free', '—')} libres)  ·  "
                f"Disco libre: {stats.get('disk_free', '—')} ({stats.get('diskp', '—')} % usado)"
            )
            disks = stats.get("disks") or []
            if disks:
                txt += "  ·  " + "; ".join(f"{d.get('n', '?')}: {d.get('d', '?')} libres" for d in disks)
            self.lbl_stats.setText(txt)
        else:
            self.bar_cpu.setValue(0)
            self.bar_ram.setValue(0)
            self.lbl_stats.setText("No disponible (Agent DVR no responde).")

        # Cámaras
        rows: list[dict] = []
        if ctx.install and ctx.client and st.get("api"):
            try:
                rows = inventory.cameras_view(ctx.client, ctx.install.xml_dir, ctx.overlay_infos())
            except AgentAPIError:
                rows = []
        self.table.setRowCount(len(rows))
        for r, cam in enumerate(rows):
            active = bool(cam.get("active", True))
            online = bool(cam.get("online"))
            vals = [
                str(cam.get("name") or ""),
                str(cam.get("oid") or cam.get("id") or ""),
                "Sí" if active else "No",
                "Sí" if online else "No",
                "Sí" if cam.get("recording") else "No",
                (f"{cam.get('width')}×{cam.get('height')}" if cam.get("width") and cam.get("height") and int(cam.get("width")) > 0 else "—"),
                str(cam.get("error") or "—"),
            ]
            for c, text in enumerate(vals):
                it = QTableWidgetItem(text)
                if c == 3:
                    it.setForeground(QColor(theme.OK if online else (theme.MUTED if not active else theme.DANGER)))
                if c == 4 and cam.get("recording"):
                    it.setForeground(QColor(theme.PURPLE))
                self.table.setItem(r, c, it)
        active_cams = [c for c in rows if c.get("active", True)]
        online_cams = [c for c in active_cams if c.get("online")]
        self.stat_cams.set_value(f"{len(online_cams)} / {len(active_cams)}", "En línea / activadas")

        # Grabaciones
        if st.get("api") and ctx.client and rows:
            try:
                summ = ctx.client.recording_summary([int(c["oid"]) for c in rows])
                total = int(summ.get("total") or 0)
                counted = int(summ.get("counted") or 0)
                size = int(summ.get("size") or 0)
                hint = f"{paths.human_bytes(size)} en {counted} archivo{'s' if counted != 1 else ''} más reciente{'s' if counted != 1 else ''}"
                if total > counted:
                    hint += f" (de {total})"
                self.stat_recordings.set_value(str(total), hint)
            except AgentAPIError:
                self.stat_recordings.set_value("—", "No disponible")
        else:
            self.stat_recordings.set_value("—", "No disponible")

        # Actividad
        self.log_view.setPlainText("\n".join(ctx.activity[-80:]))
        self.log_view.verticalScrollBar().setValue(self.log_view.verticalScrollBar().maximum())

    # -- acciones -----------------------------------------------------------
    def _after_service_change(self, message: str, kind: str = "ok") -> None:
        if self.main_window is not None and hasattr(self.main_window, "on_context_changed"):
            self.main_window.on_context_changed()
        self.banner.show_message(message, kind)
        self.refresh()

    def _start_service(self) -> None:
        if self.ctx.service is None:
            return
        self.banner.show_message("Iniciando Agent DVR…", "info")

        def work():
            ok, msg = self.ctx.service.ensure_running(timeout=45)
            return ok, msg

        def done(res) -> None:
            ok, msg = res
            self._after_service_change(("✔ " if ok else "✖ ") + msg, "ok" if ok else "error")

        run_task(self, work, done, lambda m: self._after_service_change("✖ " + m, "error"), busy_text="Iniciando Agent DVR…")

    def _stop_service(self) -> None:
        if self.ctx.service is None:
            return
        if not confirm(
            self,
            "Detener Agent DVR",
            "¿Detener el servicio de Agent DVR?\n\nSe interrumpirán el visionado y las grabaciones de todas las cámaras "
            "hasta que lo inicies de nuevo. CCTV Viewer intentará iniciarlo automáticamente la próxima vez que se abra.",
            ok_text="Detener servicio",
            cancel_text="Cancelar",
            danger=True,
        ):
            return
        self.banner.show_message("Deteniendo Agent DVR…", "info")

        def work():
            return self.ctx.service.stop()

        def done(res) -> None:
            ok, msg = res
            self.ctx.log(f"Servicio detenido: {msg}" if ok else f"Error al detener servicio: {msg}")
            self._after_service_change(("✔ " if ok else "✖ ") + msg, "ok" if ok else "error")

        run_task(self, work, done, lambda m: self._after_service_change("✖ " + m, "error"), busy_text="Deteniendo Agent DVR…")

    def _restart_service(self) -> None:
        if self.ctx.service is None:
            return
        if not confirm(
            self,
            "Reiniciar Agent DVR",
            "¿Reiniciar el servicio de Agent DVR?\n\nEl visionado y las grabaciones se interrumpirán unos segundos.",
            ok_text="Reiniciar",
        ):
            return
        self.banner.show_message("Reiniciando Agent DVR…", "info")

        def work():
            ok, msg = self.ctx.service.restart()
            if ok:
                ok = self.ctx.service.wait_for_api(45)
                msg = "Agent DVR reiniciado correctamente" if ok else "Agent DVR no respondió tras el reinicio"
            return ok, msg

        def done(res) -> None:
            ok, msg = res
            self.ctx.log(msg)
            self._after_service_change(("✔ " if ok else "✖ ") + msg, "ok" if ok else "error")

        run_task(self, work, done, lambda m: self._after_service_change("✖ " + m, "error"), busy_text="Reiniciando Agent DVR…")

    def _run_storage_mgmt(self) -> None:
        if self.ctx.client is None:
            return

        def work():
            return self.ctx.client.run_storage_management()

        def ok(res) -> None:
            result = res.get("result", "iniciada") if isinstance(res, dict) else "iniciada"
            self.ctx.log("Gestión de almacenamiento ejecutada")
            self.banner.show_message(f"Gestión de almacenamiento lanzada por Agent DVR (resultado: {result}).", "ok")
            self.refresh()

        run_task(self, work, ok, lambda m: self._after_service_change("✖ " + m, "error"), busy_text="Ejecutando gestión de almacenamiento…")

    def _backup(self) -> None:
        if self.ctx.bridge is None:
            return

        def work():
            return self.ctx.bridge.backup("manual")

        def ok(path) -> None:
            self.ctx.log(f"Copia de seguridad creada: {path}")
            self.banner.show_message(f"Copia de seguridad creada: {Path(path).name}", "ok")
            self.refresh()

        run_task(self, work, ok, lambda m: self._after_service_change("✖ " + m, "error"), busy_text="Creando copia de seguridad…")
