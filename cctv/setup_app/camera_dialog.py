"""Diálogo para agregar o editar una cámara (IP/RTSP u ONVIF)."""
from __future__ import annotations

from dataclasses import replace
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..agent import inventory
from ..agent.bridge import BridgeError
from ..agent.client import AgentAPIError
from ..agent.rtsp import (
    build_rtsp_url,
    discover_onvif,
    onvif_probe,
    parse_rtsp_url,
    redact_url,
    rtsp_probe,
)
from . import theme
from .widgets import Banner, Card, FieldRow, PasswordEdit, confirm, flat_button, run_task

QUALITY_ITEMS = [
    ("recommended", "Recomendada — subflujo en directo, flujo principal para grabar"),
    ("high", "Alta — flujo principal en directo y para grabar"),
    ("low", "Baja — subflujo en directo y para grabar"),
]


def _clean_rtsp_inputs(main_url: str, sub_url: str, user: str, pwd: str) -> tuple[str, str, str, str]:
    """Extrae credenciales incrustadas en URLs RTSP y las separa en usuario/clave.

    Agent DVR guarda las credenciales en settings.login/password y las URLs sin
    credenciales; así evitamos duplicarlas y que aparezcan en la vista previa.
    """
    def strip(u: str) -> tuple[str, str, str]:
        u = (u or "").strip()
        if not u:
            return "", "", ""
        try:
            p = parse_rtsp_url(u)
            clean = p.url(with_credentials=False)
            return clean, p.username, p.password
        except ValueError:
            return u, "", ""

    main_clean, mu, mp = strip(main_url)
    sub_clean, su, sp = strip(sub_url)
    if not user:
        user = mu or su
    if not pwd:
        pwd = mp or sp
    return main_clean, sub_clean, user, pwd


class CameraDialog(QDialog):
    def __init__(self, ctx, camera_oid: Optional[int] = None, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.camera_oid = camera_oid
        self.info: Optional[inventory.CameraInfo] = None
        if camera_oid is not None:
            self.info = ctx.camera_info(camera_oid)
        self.adding = camera_oid is None
        self._updating_preview = False
        self.setWindowTitle("Agregar cámara" if self.adding else f"Editar cámara · {self.info.name if self.info else camera_oid}")
        self.setModal(True)
        self.resize(680, 780)
        if self.info and self.info.source_kind == "onvif":
            self._build_ui()
            self._fill_from_info()
        else:
            self._build_ui()
            if self.info:
                self._fill_from_info()
        self._update_mode_ui()
        self._update_preview()

    # -- construcción -------------------------------------------------------
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 14)
        outer.setSpacing(12)

        title = QLabel("Agregar cámara" if self.adding else "Editar cámara")
        title.setObjectName("PageTitle")
        outer.addWidget(title)
        subtitle = QLabel(
            "Los datos se guardan en Agent DVR mediante su API oficial."
            if self.adding
            else "Los cambios de conexión se aplican con la API oficial de Agent DVR."
        )
        subtitle.setObjectName("PageSubtitle")
        subtitle.setWordWrap(True)
        outer.addWidget(subtitle)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(0, 0, 6, 0)
        lay.setSpacing(12)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        # --- General ---
        card = Card("Datos generales")
        self.ed_name = QLineEdit()
        self.ed_name.setPlaceholderText("Ej.: Entrada, Garaje, Salón…")
        self.ed_name.setMaxLength(100)
        card.add(FieldRow("Nombre personalizado", self.ed_name))

        self.chk_enabled = QCheckBox("Cámara activada (transmitir y permitir grabación)")
        self.chk_enabled.setChecked(True)
        card.add(self.chk_enabled)

        self.cb_type = QComboBox()
        self.cb_type.addItem("Cámara IP (RTSP / HTTP)", "ip")
        self.cb_type.addItem("Cámara ONVIF", "onvif")
        self.cb_type.currentIndexChanged.connect(self._update_mode_ui)
        card.add(FieldRow("Tipo de conexión", self.cb_type))
        lay.addWidget(card)

        # --- Conexión ---
        conn_card = Card("Conexión")
        self.stack = QStackedWidget()

        # Página IP
        ip_page = QWidget()
        ip_lay = QVBoxLayout(ip_page)
        ip_lay.setContentsMargins(0, 0, 0, 0)
        ip_lay.setSpacing(10)
        self.cb_ip_mode = QComboBox()
        self.cb_ip_mode.addItem("Introducir IP, puerto y rutas", "fields")
        self.cb_ip_mode.addItem("Introducir direcciones RTSP manualmente", "manual")
        self.cb_ip_mode.currentIndexChanged.connect(self._update_mode_ui)
        ip_lay.addWidget(FieldRow("Forma de configurar", self.cb_ip_mode))

        self.ip_stack = QStackedWidget()
        # -- modo campos --
        f = QWidget()
        fl = QVBoxLayout(f)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(10)
        row_host = QHBoxLayout()
        row_host.setSpacing(10)
        self.ed_host = QLineEdit()
        self.ed_host.setPlaceholderText("192.168.1.100")
        self.sp_port = QSpinBox()
        self.sp_port.setRange(1, 65535)
        self.sp_port.setValue(554)
        self.sp_port.setFixedWidth(110)
        row_host.addWidget(self.ed_host, 1)
        port_lbl = QLabel("Puerto")
        port_lbl.setObjectName("Muted")
        row_host.addWidget(port_lbl)
        row_host.addWidget(self.sp_port)
        host_wrap = QWidget()
        host_wrap.setLayout(row_host)
        fl.addWidget(FieldRow("IP o nombre de la cámara", host_wrap))
        self.ed_user = QLineEdit()
        self.ed_user.setPlaceholderText("Usuario de la cámara")
        fl.addWidget(FieldRow("Usuario", self.ed_user))
        self.ed_pwd = PasswordEdit("Contraseña de la cámara")
        fl.addWidget(FieldRow("Contraseña", self.ed_pwd))
        self.ed_main_path = QLineEdit()
        self.ed_main_path.setPlaceholderText("/stream1")
        fl.addWidget(
            FieldRow(
                "Ruta del flujo principal",
                self.ed_main_path,
                "Se usa para grabar. En Tapo C500: /stream1 (alta calidad).",
            )
        )
        self.ed_sub_path = QLineEdit()
        self.ed_sub_path.setPlaceholderText("/stream2")
        fl.addWidget(
            FieldRow(
                "Ruta del flujo secundario",
                self.ed_sub_path,
                "Se usa para ver en directo. En Tapo C500: /stream2 (menor consumo).",
            )
        )
        self.chk_same_path = QCheckBox("Usar la misma ruta para ambos flujos")
        self.chk_same_path.toggled.connect(self._update_mode_ui)
        fl.addWidget(self.chk_same_path)
        self.ip_stack.addWidget(f)
        # -- modo manual --
        m = QWidget()
        ml = QVBoxLayout(m)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(10)
        self.ed_main_url = QLineEdit()
        self.ed_main_url.setPlaceholderText("rtsp://usuario:contraseña@192.168.1.100:554/stream1")
        ml.addWidget(
            FieldRow(
                "URL RTSP principal",
                self.ed_main_url,
                "Flujo de grabación. Puede incluir usuario y contraseña en la URL.",
            )
        )
        self.ed_sub_url = QLineEdit()
        self.ed_sub_url.setPlaceholderText("rtsp://usuario:contraseña@192.168.1.100:554/stream2 (opcional)")
        ml.addWidget(FieldRow("URL RTSP secundaria", self.ed_sub_url, "Opcional; si se deja vacía se usa la principal."))
        self.ip_stack.addWidget(m)
        ip_lay.addWidget(self.ip_stack)
        self.stack.addWidget(ip_page)

        # Página ONVIF
        onvif_page = QWidget()
        ol = QVBoxLayout(onvif_page)
        ol.setContentsMargins(0, 0, 0, 0)
        ol.setSpacing(10)
        self.banner_onvif_edit = Banner(
            "Las cámaras ONVIF sólo permiten cambiar aquí el nombre y el estado. "
            "Para cambiar la dirección o las credenciales ONVIF, elimina la cámara y vuelve a agregarla.",
            "info",
        )
        ol.addWidget(self.banner_onvif_edit)
        self.ed_onvif = QLineEdit()
        self.ed_onvif.setPlaceholderText("http://192.168.1.100:2020/onvif/device_service")
        ol.addWidget(FieldRow("Dirección ONVIF", self.ed_onvif, "URL del servicio de dispositivos ONVIF."))
        btn_disc = flat_button("Buscar dispositivos ONVIF en la red", "")
        btn_disc.clicked.connect(self._discover_onvif)
        ol.addWidget(btn_disc)
        self.list_onvif = QListWidget()
        self.list_onvif.setMaximumHeight(90)
        self.list_onvif.setVisible(False)
        self.list_onvif.itemClicked.connect(self._pick_onvif)
        ol.addWidget(self.list_onvif)
        self.ed_onvif_user = QLineEdit()
        self.ed_onvif_user.setPlaceholderText("Usuario ONVIF")
        ol.addWidget(FieldRow("Usuario ONVIF", self.ed_onvif_user))
        self.ed_onvif_pwd = PasswordEdit("Contraseña ONVIF")
        ol.addWidget(FieldRow("Contraseña ONVIF", self.ed_onvif_pwd))
        row_prof = QHBoxLayout()
        row_prof.setSpacing(12)
        self.sp_onvif_main = QSpinBox()
        self.sp_onvif_main.setRange(-1, 32)
        self.sp_onvif_main.setValue(-1)
        self.sp_onvif_main.setSpecialValueText("Automático")
        self.sp_onvif_sub = QSpinBox()
        self.sp_onvif_sub.setRange(-1, 32)
        self.sp_onvif_sub.setValue(-1)
        self.sp_onvif_sub.setSpecialValueText("Automático")
        row_prof.addWidget(QLabel("Perfil principal"))
        row_prof.addWidget(self.sp_onvif_main)
        row_prof.addSpacing(16)
        row_prof.addWidget(QLabel("Perfil secundario"))
        row_prof.addWidget(self.sp_onvif_sub)
        row_prof.addStretch(1)
        prof_wrap = QWidget()
        prof_wrap.setLayout(row_prof)
        ol.addWidget(FieldRow("Perfiles ONVIF (índice)", prof_wrap, "Déjalos en Automático salvo que necesites elegir un perfil concreto."))
        self.stack.addWidget(onvif_page)
        conn_card.add(self.stack)

        self.cb_quality = QComboBox()
        for key, text in QUALITY_ITEMS:
            self.cb_quality.addItem(text, key)
        conn_card.add(FieldRow("Calidad de transmisión", self.cb_quality))
        lay.addWidget(conn_card)

        # --- Vista previa / prueba ---
        test_card = Card("Comprobación")
        self.lbl_preview = QLabel("—")
        self.lbl_preview.setObjectName("Mono")
        self.lbl_preview.setWordWrap(True)
        self.lbl_preview.setTextInteractionFlags(Qt.TextSelectableByMouse)
        test_card.add(FieldRow("Direcciones resultantes", self.lbl_preview))
        row_test = QHBoxLayout()
        self.btn_test = flat_button("Probar conexión", "")
        self.btn_test.clicked.connect(self._test_connection)
        self.lbl_test = Banner("", "info")
        row_test.addWidget(self.btn_test)
        row_test.addWidget(self.lbl_test, 1)
        test_card.add_layout(row_test)
        lay.addWidget(test_card);

        self.ed_notes = QLineEdit()
        self.ed_notes.setPlaceholderText("Opcional")
        notes_card = Card("Notas")
        notes_card.add(self.ed_notes)
        lay.addWidget(notes_card)
        lay.addStretch(1)

        # --- Pie ---
        footer = QHBoxLayout()
        footer.addStretch(1)
        btn_cancel = flat_button("Cancelar", "")
        btn_cancel.clicked.connect(self.reject)
        self.btn_save = flat_button("Agregar cámara" if self.adding else "Guardar cambios", "primary")
        self.btn_save.clicked.connect(self._save)
        footer.addWidget(btn_cancel)
        footer.addWidget(self.btn_save)
        outer.addLayout(footer)

        # señales de vista previa
        for w in (self.ed_host, self.ed_main_path, self.ed_sub_path, self.ed_main_url, self.ed_sub_url, self.ed_onvif):
            w.textChanged.connect(self._update_preview)
        self.sp_port.valueChanged.connect(self._update_preview)
        self.cb_quality.currentIndexChanged.connect(self._update_preview)
        self.chk_same_path.toggled.connect(self._update_preview)
        self.sp_onvif_main.valueChanged.connect(self._update_preview)
        self.sp_onvif_sub.valueChanged.connect(self._update_preview)
        self.cb_type.currentIndexChanged.connect(self._update_preview)

    # -- rellenar desde una cámara existente --------------------------------
    def _fill_from_info(self) -> None:
        info = self.info
        if not info:
            return
        self.ed_name.setText(info.name)
        self.chk_enabled.setChecked(bool(info.active))
        self.ed_notes.setText(info.notes or "")
        if info.source_kind == "onvif":
            self.cb_type.setCurrentIndex(1)
            self.ed_onvif.setText(info.videosourcestring or "ONVIF")
            self.ed_onvif.setEnabled(False)
            self.ed_onvif_user.setText(info.login)
            self.ed_onvif_pwd.setText(info.password)
            self.ed_onvif_user.setEnabled(False)
            self.ed_onvif_pwd.setEnabled(False)
            self.sp_onvif_main.setEnabled(False)
            self.sp_onvif_sub.setEnabled(False)
            # localizar botón de búsqueda dentro de la página ONVIF y deshabilitarlo
            for b in self.findChildren(QPushButton):
                if "ONVIF" in b.text():
                    b.setEnabled(False)
            self.banner_onvif_edit.setVisible(True)
            return
        self.banner_onvif_edit.setVisible(False)
        self.cb_type.setCurrentIndex(0)
        # Intentar interpretar las URLs guardadas
        main = info.main_url
        sub = info.sub_url
        self.ed_user.setText(info.login)
        self.ed_pwd.setText(info.password)
        try:
            if not main:
                raise ValueError
            pm = parse_rtsp_url(main)
            ps = parse_rtsp_url(sub) if sub else pm
            same = pm.host == ps.host and pm.port == ps.port and pm.path == ps.path and pm.scheme == ps.scheme
            if pm.host in ("", "127.0.0.1") or pm.path == "/test":
                # aun así es editable; se rellena tal cual
                pass
            self.cb_ip_mode.setCurrentIndex(0)
            self.ed_host.setText(pm.host)
            self.sp_port.setValue(pm.port)
            self.ed_main_path.setText(pm.path)
            self.ed_sub_path.setText(ps.path)
            self.chk_same_path.setChecked(same)
        except ValueError:
            # URL no parseable: mostrar en modo manual
            self.cb_ip_mode.setCurrentIndex(1)
            self.ed_main_url.setText(sub or main)
            self.ed_sub_url.setText("")
        # Calidad según las URLs guardadas
        if info.substream and info.mainstream and "?" in "":
            pass
        self._guess_quality(info)
        self._update_mode_ui()

    def _guess_quality(self, info: inventory.CameraInfo) -> None:
        sub, main = info.sub_url, info.main_url
        if sub and main and sub == main:
            # mismo flujo; no hay forma de distinguir alta/baja: recomendada
            self.cb_quality.setCurrentIndex(0)
        else:
            self.cb_quality.setCurrentIndex(0)

    # -- UI dinámica --------------------------------------------------------
    def _is_onvif(self) -> bool:
        return self.cb_type.currentData() == "onvif"

    def _manual_mode(self) -> bool:
        return self.cb_ip_mode.currentData() == "manual"

    def _update_mode_ui(self) -> None:
        editing_onvif = bool(self.info and self.info.source_kind == "onvif")
        self.stack.setCurrentIndex(1 if self._is_onvif() else 0)
        self.ip_stack.setCurrentIndex(1 if self._manual_mode() else 0)
        self.chk_same_path.setEnabled(not self.chk_same_path.isChecked() or True)
        self.ed_sub_path.setEnabled(not self.chk_same_path.isChecked())
        if self.chk_same_path.isChecked():
            self.ed_sub_path.blockSignals(True)
            self.ed_sub_path.setText(self.ed_main_path.text())
            self.ed_sub_path.blockSignals(False)
        self.lbl_preview.setVisible(True)
        if editing_onvif:
            self.banner_onvif_edit.setVisible(True)
            self.cb_type.setEnabled(False)
            self.cb_ip_mode.setEnabled(False)
        self.btn_test.setEnabled(True)
        self._update_preview()

    def _update_preview(self) -> None:
        if self._updating_preview:
            return
        self._updating_preview = True
        try:
            if self.chk_same_path.isChecked():
                self.ed_sub_path.blockSignals(True)
                self.ed_sub_path.setText(self.ed_main_path.text())
                self.ed_sub_path.blockSignals(False)
            if self._is_onvif():
                text = self.ed_onvif.text().strip() or "—"
                text = f"ONVIF: {text}"
                profs = []
                if self.sp_onvif_main.value() >= 0:
                    profs.append(f"principal={self.sp_onvif_main.value()}")
                if self.sp_onvif_sub.value() >= 0:
                    profs.append(f"secundario={self.sp_onvif_sub.value()}")
                if profs:
                    text += "  ·  " + ", ".join(profs)
            elif self._manual_mode():
                main = redact_url(self.ed_main_url.text().strip()) or "—"
                sub = redact_url(self.ed_sub_url.text().strip())
                text = f"Grabación: {main}"
                if sub and sub != main:
                    text += f"\nDirecto: {sub}"
            else:
                host = (self.ed_host.text() or "IP").strip()
                port = self.sp_port.value()
                mp = (self.ed_main_path.text() or "/").strip()
                sp = (self.ed_sub_path.text() or "/").strip()
                live, rec = self._ip_urls()
                text = f"Grabación: {redact_url(rec) or '—'}\nDirecto: {redact_url(live) or '—'}"
            self.lbl_preview.setText(text)
        finally:
            self._updating_preview = False

    def _ip_urls(self) -> tuple[str, str]:
        """Devuelve (url_directo, url_grabacion) para el modo IP actual.

        En modo campos las URLs se construyen sin credenciales (se envían aparte
        en username/password); en modo manual se devuelven tal cual.
        """
        if self._manual_mode():
            main = self.ed_main_url.text().strip()
            sub = self.ed_sub_url.text().strip() or main
            if not main:
                return "", ""
            main, sub, _, _ = _clean_rtsp_inputs(main, sub, "", "")
            quality = self.cb_quality.currentData()
            if quality == "high":
                return main, main
            if quality == "low":
                return sub, sub
            return sub, main
        host = self.ed_host.text().strip()
        if not host:
            return "", ""
        try:
            port = int(self.sp_port.value())
            mp = (self.ed_main_path.text() or "/").strip()
            sp = (self.ed_sub_path.text() or mp).strip() if not self.chk_same_path.isChecked() else mp
            main = build_rtsp_url(host, port, mp)
            sub = build_rtsp_url(host, port, sp)
        except ValueError:
            return "", ""
        quality = self.cb_quality.currentData()
        if quality == "high":
            return main, main
        if quality == "low":
            return sub, sub
        return sub, main

    def _credentials(self) -> tuple[str, str]:
        if self._manual_mode():
            main, sub, user, pwd = _clean_rtsp_inputs(
                self.ed_main_url.text(), self.ed_sub_url.text(), "", ""
            )
            return user, pwd
        return self.ed_user.text().strip(), self.ed_pwd.text()

    # -- ONVIF descubrimiento ----------------------------------------------
    def _discover_onvif(self) -> None:
        self.list_onvif.setVisible(True)
        self.list_onvif.clear()
        self.list_onvif.addItem("Buscando dispositivos ONVIF en la red…")

        def done(results) -> None:
            self.list_onvif.clear()
            if not results:
                self.list_onvif.addItem("No se encontraron dispositivos ONVIF (puedes escribir la dirección a mano)")
                return
            for r in results:
                it = QListWidgetItem(r["xaddr"])
                it.setData(Qt.UserRole, r["xaddr"])
                self.list_onvif.addItem(it)

        def fail(msg: str) -> None:
            self.list_onvif.clear()
            self.list_onvif.addItem(f"Error al buscar: {msg}")

        run_task(self, lambda: discover_onvif(3.0), done, fail)

    def _pick_onvif(self, item: QListWidgetItem) -> None:
        url = item.data(Qt.UserRole)
        if url:
            self.ed_onvif.setText(str(url))
            self._update_preview()

    # -- prueba de conexión -------------------------------------------------
    def _test_connection(self) -> None:
        if self._is_onvif():
            if self.info and self.info.source_kind == "onvif" and not self.ed_onvif.text().strip():
                self.lbl_test.show_message("La cámara ONVIF ya está guardada; la prueba requiere la dirección ONVIF.", "warn")
                return
            url = self.ed_onvif.text().strip()
            user = self.ed_onvif_user.text().strip()
            pwd = self.ed_onvif_pwd.text()
            fn = lambda: onvif_probe(url, user, pwd, timeout=5.0)  # noqa: E731
        else:
            live, rec = self._ip_urls()
            if not live or not rec:
                self.lbl_test.show_message("Completa la dirección IP / rutas o las URLs RTSP.", "warn")
                return
            user, pwd = self._credentials()

            def fn():
                ok1, msg1 = rtsp_probe(rec, user, pwd, timeout=5.0)
                if not ok1:
                    return False, f"Flujo principal: {msg1}"
                if live != rec:
                    ok2, msg2 = rtsp_probe(live, user, pwd, timeout=5.0)
                    if not ok2:
                        return False, f"Flujo principal correcto, pero el secundario falló: {msg2}"
                    return True, f"{msg1}. Flujo secundario correcto."
                return True, msg1

        self.btn_test.setEnabled(False)
        self.lbl_test.show_message("Probando conexión…", "info")

        def ok(res) -> None:
            self.btn_test.setEnabled(True)
            good, msg = res
            self.lbl_test.show_message(("✔ " if good else "✖ ") + msg, "ok" if good else "error")

        def err(msg: str) -> None:
            self.btn_test.setEnabled(True)
            self.lbl_test.show_message("✖ " + msg, "error")

        run_task(self, fn, ok, err, busy_text="Probando conexión con la cámara…")

    # -- guardar ------------------------------------------------------------
    def _apply_enabled_state(self, oid: int, want_on: bool) -> None:
        try:
            if want_on:
                self.ctx.client.switch_on(oid)
            else:
                self.ctx.client.switch_off(oid)
        except AgentAPIError as exc:
            self.ctx.log(f"No se pudo cambiar el estado de la cámara {oid}: {exc}")

    def _save(self) -> None:
        name = self.ed_name.text().strip()
        if not name:
            self.lbl_test.show_message("Escribe un nombre para la cámara.", "error")
            self.ed_name.setFocus()
            return
        if not self.ctx.client:
            self.lbl_test.show_message("Agent DVR no está disponible.", "error")
            return
        try:
            if self.adding:
                self._save_new(name)
            else:
                self._save_edit(name)
        except (AgentAPIError, BridgeError) as exc:
            self.btn_save.setEnabled(True)
            self.lbl_test.show_message("✖ " + str(exc), "error")
            self.ctx.log(f"Error al guardar cámara: {exc}")
            return

    def _save_new(self, name: str) -> None:
        enabled = self.chk_enabled.isChecked()
        notes = self.ed_notes.text().strip()
        err_banner = self.lbl_test
        if self._is_onvif():
            uri = self.ed_onvif.text().strip()
            if not uri:
                err_banner.show_message("Indica la dirección ONVIF del dispositivo.", "error")
                return
            user = self.ed_onvif_user.text().strip()
            pwd = self.ed_onvif_pwd.text()
            main_idx = self.sp_onvif_main.value()
            sub_idx = self.sp_onvif_sub.value()
            quality = self.cb_quality.currentData()
            if quality == "high":
                sub_idx = main_idx if main_idx >= 0 else -1
            elif quality == "low":
                main_idx = sub_idx if sub_idx >= 0 else main_idx
            kwargs = {"substream": sub_idx if sub_idx >= 0 else None, "mainstream": main_idx if main_idx >= 0 else None}
            add_args = dict(
                uri=uri, name=name, username=user, password=pwd, alerts=0, record=0, resize=1, notes=notes, **kwargs
            )

            def work():
                return self.ctx.client.add_onvif(**add_args)

        else:
            live, rec = self._ip_urls()
            if not live or not rec:
                err_banner.show_message("Completa la dirección IP y las rutas, o las URLs RTSP.", "error")
                return
            user, pwd = self._credentials()
            for label_txt, u in (("principal", rec), ("secundaria", live)):
                try:
                    parse_rtsp_url(u)
                except ValueError as exc:
                    err_banner.show_message(f"URL {label_txt} no válida: {exc}", "error")
                    return
            add_args = dict(
                name=name,
                substream=live,
                mainstream=rec,
                username=user,
                password=pwd,
                alerts=0,
                record=0,
                resize=1,
                notes=notes,
            )

            def work():
                return self.ctx.client.add_camera(**add_args)

        self.btn_save.setEnabled(False)
        is_onvif = self._is_onvif()

        def ok(oid) -> None:
            self.btn_save.setEnabled(True)
            oid = int(oid)
            # Estado activado/desactivado
            self._apply_enabled_state(oid, enabled)
            # Modo de grabación inicial: por movimiento (se puede cambiar en Grabaciones)
            try:
                self.ctx.client.record_on_detect(oid)
            except AgentAPIError as exc:
                self.ctx.log(f"La cámara {oid} se creó, pero no se pudo activar la grabación por movimiento: {exc}")
            # Datos inmediatos para la interfaz mientras Agent DVR vuelca objects.json
            try:
                if is_onvif:
                    overlay = inventory.CameraInfo(
                        oid=oid,
                        name=name,
                        active=enabled,
                        source_kind="onvif",
                        videosourcestring=uri,
                        login=user,
                        password=pwd,
                        notes=notes,
                        record_mode_raw=inventory.RECORDMODE_DETECT,
                    )
                else:
                    overlay = inventory.CameraInfo(
                        oid=oid,
                        name=name,
                        active=enabled,
                        source_kind="rtsp",
                        substream=live,
                        mainstream=rec,
                        login=user,
                        password=pwd,
                        notes=notes,
                        record_mode_raw=inventory.RECORDMODE_DETECT,
                    )
                self.ctx.set_camera_overlay(overlay)
            except Exception:  # noqa: BLE001
                pass
            self.ctx.sync_cameras_to_config()
            self.ctx.log(f"Cámara agregada: {name} (oid {oid})")
            self.created_oid = oid
            self.accept()

        def err(msg: str) -> None:
            self.btn_save.setEnabled(True)
            self.lbl_test.show_message("✖ " + msg, "error")
            self.ctx.log(f"Error al agregar cámara: {msg}")

        run_task(self, work, ok, err, busy_text="Agregando cámara a Agent DVR…")

    def _save_edit(self, name: str) -> None:
        oid = int(self.camera_oid)
        enabled = self.chk_enabled.isChecked()
        if self.info and self.info.source_kind == "onvif":
            # En ONVIF sólo se permite renombrar y activar/desactivar desde aquí
            def work():
                if name != self.info.name:
                    self.ctx.client.set_name(oid, name)
                self._apply_enabled_state(oid, enabled)
                return oid

            self.btn_save.setEnabled(False)

            def ok(_oid) -> None:
                self.btn_save.setEnabled(True)
                try:
                    self.ctx.set_camera_overlay(replace(self.info, name=name, active=enabled))
                except Exception:  # noqa: BLE001
                    pass
                self.ctx.sync_cameras_to_config()
                self.ctx.log(f"Cámara ONVIF actualizada: {name} (oid {oid})")
                self.accept()

            def err(msg: str) -> None:
                self.btn_save.setEnabled(True)
                self.lbl_test.show_message("✖ " + msg, "error")

            run_task(self, work, ok, err, busy_text="Guardando cambios…")
            return

        live, rec = self._ip_urls()
        if not live or not rec:
            self.lbl_test.show_message("Completa la dirección IP y las rutas, o las URLs RTSP.", "error")
            return
        user, pwd = self._credentials()
        # Si la contraseña se dejó vacía y la cámara tenía una, conservarla
        if pwd == "" and self.info and self.info.password and not self._manual_mode():
            pwd = self.info.password
        notes = self.ed_notes.text().strip()

        def work():
            self.ctx.client.edit_camera(
                oid,
                name=name,
                substream=live,
                mainstream=rec,
                username=user,
                password=pwd,
                notes=notes,
            )
            self._apply_enabled_state(oid, enabled)
            return oid

        self.btn_save.setEnabled(False)

        def ok(_oid) -> None:
            self.btn_save.setEnabled(True)
            try:
                if self.info is not None:
                    overlay = replace(
                        self.info,
                        name=name,
                        active=enabled,
                        source_kind="rtsp",
                        substream=live,
                        mainstream=rec,
                        videosourcestring="",
                        login=user,
                        password=pwd,
                        notes=notes,
                    )
                else:
                    overlay = inventory.CameraInfo(
                        oid=oid,
                        name=name,
                        active=enabled,
                        source_kind="rtsp",
                        substream=live,
                        mainstream=rec,
                        login=user,
                        password=pwd,
                        notes=notes,
                    )
                self.ctx.set_camera_overlay(overlay)
            except Exception:  # noqa: BLE001
                pass
            self.ctx.sync_cameras_to_config()
            self.ctx.log(f"Cámara actualizada: {name} (oid {oid})")
            self.accept()

        def err(msg: str) -> None:
            self.btn_save.setEnabled(True)
            self.lbl_test.show_message("✖ " + msg, "error")
            self.ctx.log(f"Error al editar cámara: {msg}")

        run_task(self, work, ok, err, busy_text="Guardando cambios en Agent DVR…")
