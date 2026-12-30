"""Contexto compartido de CCTV Setup: configuración, cliente API, servicio y puente."""
from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from .. import paths
from ..agent import inventory
from ..agent.bridge import BridgeError, ConfigBridge
from ..agent.client import AgentAPIError, AgentClient
from ..agent.service import ServiceManager, ServiceStatus
from ..appconfig import AppConfig
from ..logging_utils import get_logger

log = get_logger()


class SetupContext:
    def __init__(self):
        self.config = AppConfig.load()
        self.install: Optional["paths.AgentInstall"] = None
        self.client: Optional[AgentClient] = None
        self.service: Optional[ServiceManager] = None
        self.bridge: Optional[ConfigBridge] = None
        self.activity: list[str] = []
        # Cámaras recién guardadas vía API cuyo cambio aún no está en objects.json
        self._camera_overlay: dict[int, inventory.CameraInfo] = {}
        self.connect()

    # -- ciclo de vida ------------------------------------------------------
    def connect(self) -> Optional["paths.AgentInstall"]:
        """Detecta Agent DVR y reconstruye cliente/servicio/puente."""
        preferred_dir = self.config.agent.get("install_dir") or None
        inst = paths.detect_agent_install(preferred_dir=preferred_dir)
        if inst is None:
            inst = paths.detect_agent_install()
        self.install = inst
        if inst is not None:
            before = dict(self.config.agent)
            self.config.apply_detected_agent(inst)
            if before != self.config.agent:
                self.save_config()
        self.rebuild_services()
        return inst

    def rebuild_services(self) -> None:
        self.client = AgentClient(
            self.config.base_url,
            self.config.api_username,
            self.config.api_password,
            timeout=6.0,
        )
        if self.install is not None:
            self.service = ServiceManager(self.install, self.client)
            self.bridge = ConfigBridge(self.install, self.service, self.client, paths.backup_dir())
        else:
            self.service = None
            self.bridge = None

    def save_config(self) -> None:
        try:
            self.config.save()
        except OSError as exc:
            self.log(f"No se pudo guardar la configuración: {exc}")

    def log(self, message: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        self.activity.append(f"[{stamp}] {message}")
        if len(self.activity) > 300:
            self.activity = self.activity[-300:]
        log.info(message)

    # -- estado -------------------------------------------------------------
    def api_online(self) -> bool:
        return bool(self.client and self.client.ping(timeout=2.0))

    def status(self) -> dict:
        """Resumen para cabecera y página de estado (no lanza excepciones)."""
        out = {
            "installed": self.install is not None,
            "api": False,
            "version": "",
            "platform": "",
            "armed": None,
            "devices": 0,
            "service": None,
            "error": "",
        }
        if self.client:
            try:
                st = self.client.get_status()
                out.update(
                    api=True,
                    version=str(st.get("version") or ""),
                    armed=bool(st.get("armed")),
                    devices=int(st.get("devices") or 0),
                )
            except AgentAPIError as exc:
                out["error"] = exc.message
        if self.service:
            try:
                out["service"] = self.service.status()
            except Exception as exc:  # noqa: BLE001
                out["error"] = out["error"] or str(exc)
        return out

    # -- cámaras ------------------------------------------------------------
    def overlay_infos(self) -> dict[int, inventory.CameraInfo]:
        return dict(self._camera_overlay)

    def set_camera_overlay(self, info: inventory.CameraInfo) -> None:
        self._camera_overlay[int(info.oid)] = info

    def drop_camera_overlay(self, oid: int) -> None:
        self._camera_overlay.pop(int(oid), None)

    def _xml_infos(self) -> dict[int, inventory.CameraInfo]:
        if not self.install:
            return {}
        try:
            return {c.oid: c for c in inventory.cameras_from_objects(inventory.read_objects(self.install.xml_dir))}
        except inventory.AgentLocalConfigError:
            return {}

    def all_camera_infos(self) -> dict[int, inventory.CameraInfo]:
        infos = self._xml_infos()
        for oid, info in self._camera_overlay.items():
            if oid not in infos:
                infos[oid] = info
        return infos

    def sync_cameras_to_config(self, live_cameras: Optional[list[dict]] = None) -> list[dict]:
        """Actualiza el espejo de cámaras de config.json desde Agent DVR."""
        cams: list[dict] = []
        infos: dict[int, inventory.CameraInfo] = self.all_camera_infos()
        if self.install:
            try:
                xml_infos = self._xml_infos()
                for oid in list(self._camera_overlay):
                    if oid in xml_infos:
                        self._camera_overlay.pop(oid, None)
            except Exception:
                pass
        live = {}
        if live_cameras is None:
            if not self.client:
                return self.config.cameras
            try:
                live_cameras = self.client.list_cameras()
            except AgentAPIError:
                # Sin API y sin datos locales fiables: no vaciar el espejo de cámaras
                if not infos:
                    return self.config.cameras
                live_cameras = []
        for lv in live_cameras or []:
            live[int(lv["id"])] = lv
        if not infos and not live:
            return self.config.cameras
        # Unión de cámaras locales y en vivo
        for oid in sorted(set(infos) | set(live)):
            info = infos.get(oid)
            lv = live.get(oid, {})
            data = lv.get("data", {}) if lv else {}
            if info is not None:
                cams.append(
                    {
                        "oid": oid,
                        "name": lv.get("name") or info.name,
                        "enabled": bool(info.active),
                        "source": info.source_kind,
                    }
                )
            else:
                cams.append(
                    {
                        "oid": oid,
                        "name": lv.get("name") or f"Cámara {oid}",
                        "enabled": bool(data.get("online", True)),
                        "source": "rtsp",
                    }
                )
        self.config.set_cameras(cams)
        self.save_config()
        return cams

    def camera_info(self, oid: int) -> Optional[inventory.CameraInfo]:
        oid = int(oid)
        for c in self._xml_infos().values():
            if c.oid == oid:
                # El XML ya está actualizado: el overlay dejó de ser necesario
                self._camera_overlay.pop(oid, None)
                return c
        return self._camera_overlay.get(oid)

    # -- copia de seguridad al detectar actualización ------------------------
    def check_backup_on_version_change(self) -> Optional[str]:
        if not self.client or not self.bridge:
            return None
        try:
            version = str(self.client.get_status().get("version") or "")
        except AgentAPIError:
            return None
        if not version:
            return None
        prev = str(self.config.data.get("last_agent_version") or "")
        if not prev:
            self.config.data["last_agent_version"] = version
            self.save_config()
            return None
        if prev == version:
            return None
        msg = ""
        try:
            zp = self.bridge.backup(f"antes de actualización v{prev} a v{version}")
            msg = f"Agent DVR se actualizó de v{prev} a v{version}. Copia de seguridad creada: {zp.name}"
            self.log(msg)
            self.config.data["last_agent_version"] = version
            self.save_config()
        except BridgeError as exc:
            msg = f"Agent DVR cambió a v{version}, pero no se pudo crear la copia de seguridad: {exc}"
            self.log(msg)
        return msg
