"""Página «Grabaciones»: modos por dispositivo, duración de segmentos y calidad."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
)

from ...agent import inventory
from ...agent.client import AgentAPIError
from ...appconfig import QUALITY_OPTIONS, REC_MODE_LABELS, REC_MODES, SEGMENT_OPTIONS_MIN
from .. import theme
from ..widgets import Banner, Card, FieldRow, confirm, flat_button, label, run_task
from .base import BasePage


class RecordingPage(BasePage):
    def __init__(self, ctx, main_window=None):
        super().__init__(ctx, main_window)
        self._rows: list[dict] = []
        self._combos: dict[int, QComboBox] = {}
        self._quality_extra: Optional[int] = None
        self._build_ui()

    def _build_ui(self) -> None:
        self.banner = Banner("", "info")
        self.root.addWidget(self.banner)

        # --- ajustes globales ---
        g = Card(
            "Ajustes globales de grabación",
            "Duración de los segmentos y calidad de grabación para todas las cámaras.",
        )
        self.cb_segment = QComboBox()
        for m in SEGMENT_OPTIONS_MIN:
            self.cb_segment.addItem(f"{m} minutos", m)
        g.add(FieldRow("Duración de los segmentos", self.cb_segment))
        self.lbl_seg_current = label("", muted=True)
        g.add(self.lbl_seg_current)

        self.cb_quality = QComboBox()
        for key in ("alta", "media", "baja"):
            q_val, q_label = QUALITY_OPTIONS[key]
            self.cb_quality.addItem(f"{q_label} (calidad {q_val}/10)", int(q_val))
        g.add(FieldRow("Calidad de grabación", self.cb_quality))
        self.lbl_quality_current = label("", muted=True)
        g.add(self.lbl_quality_current)
        g.add(
            label(
                "Agent DVR cierra cada archivo de grabación al alcanzar la duración del segmento (recorder.maxrecordtime) "
                "y usa la calidad indicada al recodificar (recorder.quality). Estos dos ajustes no están disponibles en la API "
                "REST oficial, por lo que se aplican mediante el procedimiento oficial con Agent DVR detenido, copia de seguridad "
                "previa y reinicio automático. No se cortan archivos con mecanismos externos.",
                muted=True,
                wrap=True,
            )
        )
        row = QHBoxLayout()
        self.btn_apply_global = flat_button("Aplicar ajustes a todas las cámaras", "primary")
        self.btn_apply_global.clicked.connect(self._apply_global)
        row.addWidget(self.btn_apply_global)
        row.addStretch(1)
        g.add_layout(row)
        self.root.addWidget(g)

        # --- por dispositivo ---
        d = Card(
            "Grabación individual por dispositivo",
            "Elige cómo debe grabar cada cámara. Los cambios de modo se aplican al instante mediante la API oficial de Agent DVR "
            "(sin reiniciar el servicio).",
        )
        quick = QHBoxLayout()
        quick.setSpacing(8)
        quick.addWidget(label("Marcar todas como:", muted=True))
        for mode in ("constant", "detect", "manual"):
            b = flat_button(REC_MODE_LABELS[mode])
            b.clicked.connect(lambda _checked=False, m=mode: self._mark_all(m))
            quick.addWidget(b)
        quick.addStretch(1)
        self.btn_refresh = flat_button("⟳  Actualizar", "ghost")
        self.btn_refresh.clicked.connect(self.refresh)
        quick.addWidget(self.btn_refresh)
        d.add_layout(quick)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Cámara", "Estado", "Modo de grabación", "Grabando ahora"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(46)
        self.table.setMinimumHeight(220)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.Fixed)
        self.table.setColumnWidth(2, 240)
        hh.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        d.add(self.table)

        row2 = QHBoxLayout()
        self.btn_save_modes = flat_button("Guardar modos de grabación", "primary")
        self.btn_save_modes.clicked.connect(self._save_modes)
        row2.addWidget(self.btn_save_modes)
        row2.addStretch(1)
        d.add_layout(row2)
        self.root.addWidget(d, 1)

        self.root.addWidget(
            label(
                "«Continua 24/7» graba sin interrupción. «Por movimiento» graba cuando el detector de movimiento de Agent DVR "
                "detecta actividad (y activa el detector). «No grabar (manual)» desactiva la grabación automática; podrás "
                "seguir iniciando una grabación manual desde Agent DVR.",
                muted=True,
                wrap=True,
            )
        )

    # -- datos --------------------------------------------------------------
    def refresh(self) -> None:
        self._combos.clear()
        self.table.setRowCount(0)
        self._rows = []
        if self.ctx.install is None or self.ctx.client is None:
            self.banner.show_message("No se encontró Agent DVR en este equipo.", "warn")
            return
        try:
            rows = inventory.cameras_view(self.ctx.client, self.ctx.install.xml_dir, self.ctx.overlay_infos())
        except AgentAPIError as exc:
            self.banner.show_message(f"No se puede consultar Agent DVR: {exc.message}", "error")
            return
        # Modo real y estado de grabación en vivo vía API
        for cam in rows:
            oid = int(cam["oid"])
            try:
                st = self.ctx.client.get_object_status(2, oid)
                rm = st.get("recordMode")
                if rm is not None:
                    cam["mode"] = inventory.RECORDMODE_TO_MODE.get(int(rm), cam.get("mode", "manual"))
                cam["recording"] = bool(st.get("recording", cam.get("recording", False)))
            except (AgentAPIError, TypeError, ValueError):
                pass
        self._rows = rows
        self.banner.setVisible(False)
        self._fill_globals(rows)
        self._fill_table(rows)

    def _fill_globals(self, rows: list[dict]) -> None:
        defaults = inventory.recording_defaults(
            [
                inventory.CameraInfo(oid=int(r["oid"]), name=str(r["name"]), max_record_seconds=int(r.get("max_record_seconds") or 900), quality=int(r.get("quality") or 5))
                for r in rows
            ]
        )
        seg_min = int(defaults["segment_minutes"])
        q_val = int(defaults["quality"])
        # Segmento
        idx = self.cb_segment.findData(seg_min)
        if idx >= 0:
            self.cb_segment.setCurrentIndex(idx)
        else:
            # valor no estándar: mostrar el más cercano sin engañar en la etiqueta
            closest = min(SEGMENT_OPTIONS_MIN, key=lambda m: abs(m - seg_min))
            self.cb_segment.setCurrentIndex(self.cb_segment.findData(closest))
        self.lbl_seg_current.setText(f"Valor actual en Agent DVR: {seg_min} minuto{'s' if seg_min != 1 else ''} por segmento.")
        # Calidad
        self._quality_extra = None
        # quitar posible elemento extra anterior
        while self.cb_quality.count() > 3:
            self.cb_quality.removeItem(self.cb_quality.count() - 1)
        idx = self.cb_quality.findData(q_val)
        if idx < 0:
            self.cb_quality.addItem(f"Actual ({q_val}/10)", q_val)
            self._quality_extra = q_val
            idx = self.cb_quality.count() - 1
        self.cb_quality.setCurrentIndex(idx)
        lvl = {"alta": "Alta", "media": "Media", "baja": "Baja"}.get(
            {8: "alta", 5: "media", 3: "baja"}.get(q_val, ""), f"Personalizada ({q_val}/10)"
        )
        self.lbl_quality_current.setText(f"Valor actual en Agent DVR: {q_val}/10 ({lvl}).")

    def _fill_table(self, rows: list[dict]) -> None:
        self.table.setRowCount(len(rows))
        for r, cam in enumerate(rows):
            oid = int(cam["oid"])
            active = bool(cam.get("active", True))
            online = bool(cam.get("online"))
            name = str(cam.get("name") or f"Cámara {oid}")
            it_name = QTableWidgetItem(f"{name}  ·  ID {oid}")
            it_name.setData(Qt.UserRole, oid)
            f = it_name.font()
            f.setBold(True)
            it_name.setFont(f)
            self.table.setItem(r, 0, it_name)
            if not active:
                st_txt, st_col = "Desactivada", theme.MUTED
            elif online:
                st_txt, st_col = "En línea", theme.OK
            else:
                st_txt, st_col = "Sin conexión", theme.DANGER
            it_st = QTableWidgetItem("● " + st_txt)
            it_st.setForeground(QColor(st_col))
            self.table.setItem(r, 1, it_st)

            combo = QComboBox()
            for mode in REC_MODES:
                combo.addItem(REC_MODE_LABELS[mode], mode)
            mode = cam.get("mode", "manual")
            idx = combo.findData(mode)
            combo.setCurrentIndex(idx if idx >= 0 else combo.findData("manual"))
            combo.setEnabled(active)
            self._combos[oid] = combo
            self.table.setCellWidget(r, 2, combo)

            rec = bool(cam.get("recording"))
            it_rec = QTableWidgetItem("● Grabando" if rec else "—")
            it_rec.setForeground(QColor(theme.PURPLE if rec else theme.MUTED))
            self.table.setItem(r, 3, it_rec)

    # -- acciones -----------------------------------------------------------
    def _mark_all(self, mode: str) -> None:
        for oid, combo in self._combos.items():
            if not combo.isEnabled():
                continue
            idx = combo.findData(mode)
            if idx >= 0:
                combo.setCurrentIndex(idx)
        self.banner.show_message(
            "Modos marcados en la tabla. Pulsa «Guardar modos de grabación» para aplicarlos en Agent DVR.", "info"
        )

    def _apply_global(self) -> None:
        if self.ctx.bridge is None:
            return
        segment_min = int(self.cb_segment.currentData())
        quality = int(self.cb_quality.currentData())
        if not confirm(
            self,
            "Aplicar ajustes de grabación",
            f"Se aplicarán a todas las cámaras:\n\n"
            f"  • Duración de segmento: {segment_min} minutos\n"
            f"  • Calidad de grabación: {quality}/10\n\n"
            "Para guardar estos ajustes es necesario detener Agent DVR y reiniciarlo (unos segundos). "
            "Se creará una copia de seguridad antes del cambio. La grabación se reanudará automáticamente.",
            ok_text="Aplicar y reiniciar",
        ):
            return

        def work():
            return self.ctx.bridge.update_recording_settings(segment_seconds=segment_min * 60, quality=quality)

        def ok(res) -> None:
            rec = self.ctx.config.recording
            rec["segment_minutes"] = segment_min
            rec["quality"] = {8: "alta", 5: "media", 3: "baja"}.get(quality, rec.get("quality", "media"))
            self.ctx.save_config()
            self.ctx.log(f"Ajustes de grabación aplicados: segmento {segment_min} min, calidad {quality}")
            if res.changed:
                msg = "Ajustes de grabación aplicados. " + "; ".join(res.changed[:8])
                if len(res.changed) > 8:
                    msg += f" … (+{len(res.changed) - 8} cambios)"
                if res.backup_path:
                    msg += f" · Copia: {res.backup_path.name}"
                self.banner.show_message(msg, "ok")
            else:
                self.banner.show_message("Los ajustes de grabación ya tenían esos valores.", "info")
            self.refresh()

        def err(msg: str) -> None:
            self.banner.show_message("✖ " + msg, "error")
            self.refresh()

        self.btn_apply_global.setEnabled(False)

        def ok_wrap(res) -> None:
            self.btn_apply_global.setEnabled(True)
            ok(res)

        def err_wrap(msg: str) -> None:
            self.btn_apply_global.setEnabled(True)
            err(msg)

        run_task(self, work, ok_wrap, err_wrap, busy_text="Guardando ajustes de grabación y reiniciando Agent DVR…")

    def _save_modes(self) -> None:
        if self.ctx.client is None:
            return
        current = {int(c["oid"]): c.get("mode", "manual") for c in self._rows}
        desired: dict[int, str] = {}
        for oid, combo in self._combos.items():
            if not combo.isEnabled():
                continue
            mode = combo.currentData()
            if mode != current.get(oid):
                desired[oid] = mode
        if not desired:
            self.banner.show_message("No hay cambios de modo que guardar.", "info")
            return
        names = {int(c["oid"]): str(c.get("name") or f"Cámara {c['oid']}") for c in self._rows}
        lines = [f"  • {names.get(oid, oid)}: {REC_MODE_LABELS[mode]}" for oid, mode in desired.items()]
        if not confirm(
            self,
            "Guardar modos de grabación",
            "Se aplicarán estos modos mediante la API oficial de Agent DVR:\n\n" + "\n".join(lines),
            ok_text="Aplicar modos",
        ):
            return

        def work():
            results: list[tuple[int, str, bool, str]] = []
            for oid, mode in desired.items():
                try:
                    if mode == "constant":
                        self.ctx.client.record_constant(oid)
                    elif mode == "detect":
                        self.ctx.client.record_on_detect(oid)
                    else:
                        self.ctx.client.recording_off(oid)
                    results.append((oid, mode, True, ""))
                except AgentAPIError as exc:
                    results.append((oid, mode, False, exc.message))
            return results

        def ok(results) -> None:
            ok_modes = 0
            errors = []
            for oid, mode, good, err in results:
                if good:
                    ok_modes += 1
                    self.ctx.config.set_device_mode(oid, mode)
                else:
                    errors.append(f"{names.get(oid, oid)}: {err}")
            self.ctx.save_config()
            self.ctx.log(f"Modos de grabación actualizados: {ok_modes} correctos, {len(errors)} errores")
            if errors:
                self.banner.show_message(
                    f"Se aplicaron {ok_modes} modos, pero hubo errores: " + "; ".join(errors), "error"
                )
            else:
                self.banner.show_message(
                    f"Modos de grabación aplicados correctamente a {ok_modes} cámara{'s' if ok_modes != 1 else ''}.",
                    "ok",
                )
            self.refresh()

        def err(msg: str) -> None:
            self.banner.show_message("✖ " + msg, "error")

        self.btn_save_modes.setEnabled(False)

        def ok_wrap(res) -> None:
            self.btn_save_modes.setEnabled(True)
            ok(res)

        def err_wrap(msg: str) -> None:
            self.btn_save_modes.setEnabled(True)
            err(msg)

        run_task(self, work, ok_wrap, err_wrap, busy_text="Aplicando modos de grabación en Agent DVR…")
