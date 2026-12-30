"""Página «Almacenamiento»: ubicación de grabaciones y retención automática."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QSpinBox,
    QVBoxLayout,
)

from ... import paths
from ...agent import inventory
from ...agent.client import AgentAPIError
from ...appconfig import RETENTION_OPTIONS_DAYS
from .. import theme
from ..widgets import Banner, Card, FieldRow, StatCard, confirm, flat_button, label, run_task
from .base import BasePage

_RETENTION_CHOICES = [("off", "Desactivada (no borrar automáticamente)")] + [
    (str(d), f"{d} día{'s' if d != 1 else ''}") for d in RETENTION_OPTIONS_DAYS
] + [("custom", "Personalizado…")]


class _MoveDialog(QDialog):
    def __init__(self, old_path: str, new_path: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Cambiar ubicación de las grabaciones")
        self.setModal(True)
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(12)
        title = QLabel("Cambiar ubicación de las grabaciones")
        title.setObjectName("CardTitle")
        lay.addWidget(title)
        txt = QLabel(
            "Agent DVR dejará de escribir en la ubicación actual y pasará a usar la nueva.\n\n"
            "Para aplicar el cambio es necesario detener Agent DVR y volver a iniciarlo. "
            "Antes se creará una copia de seguridad de su configuración."
        )
        txt.setWordWrap(True)
        lay.addWidget(txt)
        row_old = QLabel(f"<b>Actual:</b> {old_path}")
        row_old.setWordWrap(True)
        row_old.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(row_old)
        row_new = QLabel(f"<b>Nueva:</b> {new_path}")
        row_new.setWordWrap(True)
        row_new.setTextInteractionFlags(Qt.TextSelectableByMouse)
        row_new.setStyleSheet(f"color: {theme.ACCENT};")
        lay.addWidget(row_new)
        self.chk_move = QCheckBox("Mover las grabaciones existentes a la nueva ubicación (recomendado)")
        self.chk_move.setChecked(True)
        lay.addWidget(self.chk_move)
        note = QLabel(
            "Si lo desmarcas, las grabaciones antiguas permanecerán en la carpeta anterior y Agent DVR no las mostrará "
            "en su lista de grabaciones hasta que las muevas manualmente."
        )
        note.setObjectName("Muted")
        note.setWordWrap(True)
        lay.addWidget(note)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = flat_button("Cancelar")
        cancel.clicked.connect(self.reject)
        ok = flat_button("Cambiar ubicación", "primary")
        ok.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(ok)
        lay.addLayout(row)


class StoragePage(BasePage):
    def __init__(self, ctx, main_window=None):
        super().__init__(ctx, main_window)
        self.info: dict = {}
        self._loading = False
        self._build_ui()

    # -- interfaz -----------------------------------------------------------
    def _build_ui(self) -> None:
        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.stat_unit = StatCard("Unidad", "—", "Unidad de la ruta actual", theme.ACCENT)
        self.stat_total = StatCard("Espacio total", "—", "", theme.TEXT)
        self.stat_used = StatCard("Espacio utilizado", "—", "", theme.WARN)
        self.stat_free = StatCard("Espacio disponible", "—", "", theme.OK)
        for s in (self.stat_unit, self.stat_total, self.stat_used, self.stat_free):
            stats.addWidget(s)
        self.root.addLayout(stats)

        self.banner = Banner("", "info")
        self.root.addWidget(self.banner)

        # --- ubicación actual ---
        loc = Card(
            "Ubicación de las grabaciones",
            "Carpeta donde Agent DVR guarda las grabaciones de todas las cámaras.",
        )
        self.lbl_path = QLabel("—")
        self.lbl_path.setObjectName("Mono")
        self.lbl_path.setWordWrap(True)
        self.lbl_path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        loc.add(FieldRow("Ruta de almacenamiento", self.lbl_path))
        self.lbl_summary = label("", muted=True, wrap=True)
        loc.add(self.lbl_summary)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setFormat("%p % usado")
        loc.add(self.bar)
        row = QHBoxLayout()
        self.btn_change = flat_button("Cambiar ubicación…", "primary")
        self.btn_change.clicked.connect(self._change_location)
        self.btn_open = flat_button("Abrir carpeta")
        self.btn_open.clicked.connect(self._open_folder)
        self.btn_refresh = flat_button("⟳  Actualizar", "ghost")
        self.btn_refresh.clicked.connect(self.refresh)
        row.addWidget(self.btn_change)
        row.addWidget(self.btn_open)
        row.addStretch(1)
        row.addWidget(self.btn_refresh)
        loc.add_layout(row)
        self.root.addWidget(loc)

        # --- retención ---
        ret = Card(
            "Retención automática",
            "Agent DVR elimina automáticamente las grabaciones más antiguas cuando superan la antigüedad "
            "o el tamaño máximo indicados. CCTV Setup nunca borra archivos directamente.",
        )
        self.cb_retention = QComboBox()
        for key, text in _RETENTION_CHOICES:
            self.cb_retention.addItem(text, key)
        self.cb_retention.currentIndexChanged.connect(self._retention_changed)
        ret.add(FieldRow("Conservar grabaciones durante", self.cb_retention))
        self.sp_custom_days = QSpinBox()
        self.sp_custom_days.setRange(1, 3650)
        self.sp_custom_days.setValue(10)
        self.sp_custom_days.setSuffix(" días")
        self.sp_custom_days.setFixedWidth(150)
        self.custom_wrap = FieldRow("Días personalizados", self.sp_custom_days)
        ret.add(self.custom_wrap)
        self.sp_max_gb = QDoubleSpinBox()
        self.sp_max_gb.setRange(0, 200000)
        self.sp_max_gb.setDecimals(1)
        self.sp_max_gb.setSingleStep(5)
        self.sp_max_gb.setValue(0)
        self.sp_max_gb.setSuffix(" GB")
        self.sp_max_gb.setSpecialValueText("Sin límite de tamaño")
        self.sp_max_gb.setFixedWidth(210)
        ret.add(
            FieldRow(
                "Límite máximo de almacenamiento",
                self.sp_max_gb,
                "0 = sin límite de tamaño. La antigüedad máxima se sigue aplicando si está activada.",
            )
        )
        row2 = QHBoxLayout()
        self.btn_save_ret = flat_button("Guardar retención", "primary")
        self.btn_save_ret.clicked.connect(self._save_retention)
        self.btn_run_mgmt = flat_button("Ejecutar gestión de almacenamiento ahora")
        self.btn_run_mgmt.clicked.connect(self._run_mgmt_now)
        row2.addWidget(self.btn_save_ret)
        row2.addWidget(self.btn_run_mgmt)
        row2.addStretch(1)
        ret.add_layout(row2)
        info_txt = label(
            "Los límites se aplican en la ubicación de almacenamiento de Agent DVR (nivel de servidor), por lo que "
            "afectan al conjunto de todas las cámaras. Agent DVR revisa el almacenamiento periódicamente; si quieres "
            "aplicarlo de inmediato pulsa «Ejecutar gestión de almacenamiento ahora».",
            muted=True,
            wrap=True,
        )
        ret.add(info_txt)
        self.root.addWidget(ret)
        self.root.addStretch(1)

    # -- datos --------------------------------------------------------------
    def refresh(self) -> None:
        if self.ctx.install is None or self.ctx.client is None:
            self.banner.show_message("No se encontró Agent DVR en este equipo.", "warn")
            return
        directory_id = int(self.ctx.config.storage.get("directory_id") or 0)
        try:
            info = inventory.storage_info(self.ctx.client, self.ctx.install.xml_dir, directory_id)
        except Exception as exc:  # noqa: BLE001
            self.banner.show_message(f"No se pudo leer la configuración de almacenamiento: {exc}", "error")
            return
        self.info = info
        path = info.get("path") or ""
        self.lbl_path.setText(path or "—")
        self.lbl_summary.setText(info.get("summary") or "")
        self._update_disk(path)
        self._fill_retention(info)
        self._retention_changed()

    def _update_disk(self, path: str) -> None:
        if not path:
            for s in (self.stat_total, self.stat_used, self.stat_free):
                s.set_value("—")
            self.bar.setValue(0)
            return
        usage = paths.disk_usage_info(path)
        self.stat_unit.set_value(paths.drive_label(path), "Unidad de la ruta actual")
        if not usage.get("ok"):
            self.stat_total.set_value("—", usage.get("error", ""))
            self.stat_used.set_value("—")
            self.stat_free.set_value("—")
            self.bar.setValue(0)
            return
        self.stat_total.set_value(paths.human_bytes(usage["total"]), path)
        self.stat_used.set_value(paths.human_bytes(usage["used"]), f"{usage['percent']} % del total")
        self.stat_free.set_value(paths.human_bytes(usage["free"]), "Disponible en la unidad")
        self.bar.setValue(int(round(usage["percent"])))

    def _fill_retention(self, info: dict) -> None:
        self._loading = True
        try:
            enabled = bool(info.get("management"))
            hours = float(info.get("max_age_hours") or 0)
            size_mb = float(info.get("max_size_mb") or 0)
            days = hours / 24.0 if hours > 0 else 0
            idx = 0
            if enabled and days > 0:
                matched = False
                for i, (key, _txt) in enumerate(_RETENTION_CHOICES):
                    if key.isdigit() and abs(float(key) - days) < 0.01:
                        idx = i
                        matched = True
                        break
                if not matched:
                    idx = len(_RETENTION_CHOICES) - 1
                    self.sp_custom_days.setValue(max(1, int(round(days))))
            elif enabled and days == 0:
                # Gestión activada sin antigüedad (sólo tamaño)
                idx = len(_RETENTION_CHOICES) - 1
                self.sp_custom_days.setValue(1)
            self.cb_retention.setCurrentIndex(idx)
            self.sp_max_gb.setValue(max(0.0, size_mb / 1024.0) if enabled else 0.0)
        finally:
            self._loading = False

    def _retention_changed(self) -> None:
        key = self.cb_retention.currentData()
        self.custom_wrap.setVisible(key == "custom")

    # -- acciones -----------------------------------------------------------
    def _open_folder(self) -> None:
        path = Path(self.info.get("path") or "")
        if not path:
            return
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        if path.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        else:
            self.banner.show_message("La carpeta de almacenamiento todavía no existe.", "warn")

    def _change_location(self) -> None:
        if self.ctx.bridge is None or self.ctx.install is None:
            return
        current = self.info.get("path") or ""
        start_dir = current if current and Path(current).exists() else str(Path.home())
        chosen = QFileDialog.getExistingDirectory(
            self,
            "Seleccionar carpeta para las grabaciones",
            start_dir,
            QFileDialog.ShowDirsOnly,
        )
        if not chosen:
            return
        chosen = os.path.normpath(chosen)
        cur_norm = os.path.normpath(current) if current else ""
        if cur_norm and chosen == cur_norm:
            self.banner.show_message("La carpeta seleccionada es la ubicación actual.", "info")
            return
        try:
            Path(chosen).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.banner.show_message(f"No se puede crear o usar la carpeta seleccionada: {exc}", "error")
            return
        dlg = _MoveDialog(current, chosen + (os.sep if not chosen.endswith(os.sep) else ""), self)
        if not dlg.exec():
            return
        migrate = dlg.chk_move.isChecked()
        directory_id = int(self.info.get("id", self.ctx.config.storage.get("directory_id") or 0))
        new_entry = chosen + (os.sep if not chosen.endswith(os.sep) else "")

        def work():
            return self.ctx.bridge.update_storage(directory_id=directory_id, entry=new_entry, migrate=migrate)

        def ok(res) -> None:
            self.ctx.config.storage["path"] = new_entry
            self.ctx.config.storage["directory_id"] = directory_id
            self.ctx.save_config()
            self.ctx.log("Ubicación de almacenamiento cambiada a " + new_entry)
            msg = "Ubicación actualizada. " + "; ".join(res.changed)
            if res.backup_path:
                msg += f" · Copia: {res.backup_path.name}"
            self.banner.show_message(msg, "ok")
            self.refresh()

        def err(msg: str) -> None:
            self.banner.show_message("✖ " + msg, "error")
            self.refresh()

        self.btn_change.setEnabled(False)

        def ok_wrap(res) -> None:
            self.btn_change.setEnabled(True)
            ok(res)

        def err_wrap(msg: str) -> None:
            self.btn_change.setEnabled(True)
            err(msg)

        run_task(
            self,
            work,
            ok_wrap,
            err_wrap,
            busy_text="Moviendo grabaciones (si las hay), guardando la nueva ubicación y reiniciando Agent DVR…",
        )

    def _save_retention(self) -> None:
        if self.ctx.bridge is None:
            return
        key = self.cb_retention.currentData()
        if key == "off":
            enable = False
            days = 0
        elif key == "custom":
            enable = True
            days = int(self.sp_custom_days.value())
        else:
            enable = True
            days = int(key)
        max_gb = float(self.sp_max_gb.value())
        if enable and days <= 0 and max_gb <= 0:
            self.banner.show_message("Indica una antigüedad o un límite de tamaño mayor que cero.", "warn")
            return
        if not confirm(
            self,
            "Guardar retención automática",
            "Se guardarán los límites de retención en Agent DVR.\n\n"
            "Para modificar la configuración interna de Agent DVR es necesario detenerlo y reiniciarlo "
            "(unos segundos). Se creará una copia de seguridad antes del cambio. "
            "Agent DVR se encargará de eliminar las grabaciones antiguas según los límites; "
            "CCTV Setup no borra archivos directamente.",
            ok_text="Guardar y aplicar",
        ):
            return
        max_age_hours = float(days * 24) if enable else 0
        max_size_mb = max_gb * 1024.0 if enable else 0
        directory_id = int(self.info.get("id", self.ctx.config.storage.get("directory_id") or 0))

        def work():
            return self.ctx.bridge.update_storage(
                directory_id=directory_id,
                enable_management=enable,
                max_age_hours=max_age_hours,
                max_size_mb=max_size_mb,
            )

        def ok(res) -> None:
            st = self.ctx.config.storage
            st["management_enabled"] = enable
            st["retention_days"] = int(days) if enable and 0 < days <= 30 else (st.get("retention_days") or 7)
            if apply_is_custom:
                st["custom_days"] = int(days)
            st["max_size_gb"] = max_gb
            self.ctx.save_config()
            self.ctx.log("Retención automática actualizada")
            if res.changed:
                msg = "Retención guardada. " + "; ".join(res.changed)
                if res.backup_path:
                    msg += f" · Copia: {res.backup_path.name}"
                self.banner.show_message(msg, "ok")
            else:
                self.banner.show_message("La retención ya estaba configurada con esos valores.", "info")
            self.refresh()

        def err(msg: str) -> None:
            self.banner.show_message("✖ " + msg, "error")
            self.refresh()

        apply_is_custom = key == "custom"
        self.btn_save_ret.setEnabled(False)

        def ok_wrap(res) -> None:
            self.btn_save_ret.setEnabled(True)
            ok(res)

        def err_wrap(msg: str) -> None:
            self.btn_save_ret.setEnabled(True)
            err(msg)

        run_task(
            self,
            work,
            ok_wrap,
            err_wrap,
            busy_text="Guardando la retención y reiniciando Agent DVR…",
        )

    def _run_mgmt_now(self) -> None:
        if self.ctx.client is None:
            return

        def work():
            return self.ctx.client.run_storage_management()

        def ok(res) -> None:
            result = res.get("result", "iniciada") if isinstance(res, dict) else "iniciada"
            self.banner.show_message(
                f"Gestión de almacenamiento lanzada por Agent DVR (resultado: {result}). "
                "Agent DVR eliminará las grabaciones que superen los límites configurados.",
                "ok",
            )
            self.ctx.log("Gestión de almacenamiento ejecutada manualmente")

        def err(msg: str) -> None:
            self.banner.show_message("✖ " + msg, "error")

        run_task(self, work, ok, err, busy_text="Ejecutando la gestión de almacenamiento de Agent DVR…")
