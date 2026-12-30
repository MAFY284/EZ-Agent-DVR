"""Secuencia de arranque de CCTV Viewer (se ejecuta en un hilo secundario).

Pasos: configuración → instalación de Agent DVR → API/servicio (arrancarlo si
está detenido) → comprobación de cámaras → listo para abrir la vista.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .. import paths
from ..agent import inventory
from ..agent.bridge import ConfigBridge
from ..agent.client import AgentAPIError, AgentClient
from ..agent.service import ServiceManager
from ..appconfig import AppConfig


@dataclass
class ViewerStartupResult:
    ok: bool
    code: str = ""  # ok | missing_config | not_installed | auth_failed | service_failed | no_cameras | error
    message: str = ""
    config: Optional[AppConfig] = None
    install: Optional["paths.AgentInstall"] = None
    client: Optional[AgentClient] = None
    service: Optional[ServiceManager] = None
    camera_ids: list[int] = field(default_factory=list)
    offline_ids: list[int] = field(default_factory=list)
    version: str = ""


def viewer_enabled_camera_ids(client: AgentClient, xml_dir: Optional[Path], config: AppConfig) -> tuple[list[int], list[int], int]:
    """Devuelve (cámaras activadas, cámaras activadas sin conexión, total cámaras)."""
    objects = client.load_objects()
    live = {int(o["id"]): o for o in objects.get("objectList", []) if int(o.get("typeID", 0)) == 2}
    info_map: dict[int, "inventory.CameraInfo"] = {}
    if xml_dir is not None:
        try:
            info_map = {c.oid: c for c in inventory.cameras_from_objects(inventory.read_objects(xml_dir))}
        except inventory.AgentLocalConfigError:
            info_map = {}
    mirror = {int(c.get("oid", 0)): bool(c.get("enabled", True)) for c in config.cameras}
    # El XML de Agent manda cuando conoce la cámara; si aún no la ha volcado
    # (escritura perezosa), se usa el espejo de config.json y, por último, se
    # considera activada.
    active_ids: list[int] = []
    for oid in sorted(live):
        if oid in info_map:
            enabled = bool(info_map[oid].active)
        elif oid in mirror:
            enabled = mirror[oid]
        else:
            enabled = True
        if enabled:
            active_ids.append(oid)
    offline: list[int] = []
    for oid in active_ids:
        data = live.get(oid, {}).get("data", {}) or {}
        if not bool(data.get("online")):
            offline.append(oid)
    return sorted(set(active_ids)), offline, len(live)


def prepare_viewer(progress: Optional[Callable[[str], None]] = None) -> ViewerStartupResult:
    def say(msg: str) -> None:
        if progress:
            try:
                progress(msg)
            except Exception:
                pass

    try:
        say("Cargando configuración…")
        config = AppConfig.load()
        if not config.is_configured():
            return ViewerStartupResult(False, "missing_config", "La configuración inicial no está completa.", config=config)

        say("Localizando Agent DVR…")
        install = paths.detect_agent_install(
            preferred_dir=config.agent.get("install_dir") or None,
        )
        if install is None:
            install = paths.detect_agent_install()
        if install is None:
            return ViewerStartupResult(
                False,
                "not_installed",
                "No se encontró Agent DVR en este equipo. Instálalo o revisa la ruta desde CCTV Setup.",
                config=config,
            )
        # Sincronizar datos detectados (instalación / puerto)
        before = dict(config.agent)
        config.apply_detected_agent(install)
        if before != config.agent:
            config.save()

        client = AgentClient(config.base_url, config.api_username, config.api_password, timeout=6.0)
        service = ServiceManager(install, client)

        say("Comprobando Agent DVR…")
        if not client.ping(timeout=2.0):
            say("Agent DVR está detenido. Iniciando el servicio…")
            ok, msg = service.ensure_running(progress=say, timeout=45.0)
            if not ok:
                return ViewerStartupResult(
                    False,
                    "service_failed",
                    "No se pudo iniciar Agent DVR automáticamente: " + msg,
                    config=config,
                    install=install,
                    client=client,
                    service=service,
                )
            say("Agent DVR está disponible. Esperando a las cámaras…")
            time.sleep(0.8)

        try:
            status = client.get_status()
        except AgentAPIError as exc:
            code = "auth_failed" if exc.status in (401, 403) else "service_failed"
            msg = (
                "Agent DVR rechazó las credenciales de la API. Revisa el acceso en CCTV Setup."
                if code == "auth_failed"
                else exc.message
            )
            return ViewerStartupResult(False, code, msg, config=config, install=install, client=client, service=service)
        version = str(status.get("version") or "")

        # Copia de seguridad automática si Agent DVR se ha actualizado
        prev_version = str(config.data.get("last_agent_version") or "")
        if prev_version and version and prev_version != version:
            say("Agent DVR se actualizó. Creando copia de seguridad de la configuración…")
            try:
                bridge = ConfigBridge(install, service, client, paths.backup_dir())
                bridge.backup(f"antes de actualización v{prev_version} a v{version}")
                config.data["last_agent_version"] = version
                config.save()
            except Exception:
                pass
        elif version and not prev_version:
            config.data["last_agent_version"] = version
            config.save()

        say("Comprobando cámaras configuradas…")
        try:
            ids, offline, total = viewer_enabled_camera_ids(client, install.xml_dir, config)
        except AgentAPIError as exc:
            return ViewerStartupResult(False, "service_failed", exc.message, config=config, install=install, client=client, service=service)
        if not ids:
            return ViewerStartupResult(
                False,
                "no_cameras",
                "No hay cámaras activadas en Agent DVR. Agrega o activa al menos una cámara desde CCTV Setup.",
                config=config,
                install=install,
                client=client,
                service=service,
                version=version,
            )

        # Refrescar espejo de config.json sin bloquear el arranque
        try:
            live_cams = client.list_cameras()
            cams_mirror = []
            try:
                infos = {c.oid: c for c in inventory.cameras_from_objects(inventory.read_objects(install.xml_dir))}
            except inventory.AgentLocalConfigError:
                infos = {}
            old_mirror = {int(c.get("oid", 0)): c for c in config.cameras}
            for lv in live_cams:
                oid = int(lv["id"])
                info = infos.get(oid)
                prev = old_mirror.get(oid, {})
                if info is not None:
                    enabled = bool(info.active)
                    source = info.source_kind
                elif prev:
                    enabled = bool(prev.get("enabled", True))
                    source = str(prev.get("source") or "rtsp")
                else:
                    enabled = True
                    source = "rtsp"
                cams_mirror.append(
                    {
                        "oid": oid,
                        "name": lv.get("name") or (info.name if info else prev.get("name") or f"Cámara {oid}"),
                        "enabled": enabled,
                        "source": source,
                    }
                )
            config.set_cameras(cams_mirror)
            config.save()
        except Exception:
            pass

        say("Preparando la vista en directo…")
        return ViewerStartupResult(
            True,
            "ok",
            "Listo",
            config=config,
            install=install,
            client=client,
            service=service,
            camera_ids=ids,
            offline_ids=offline,
            version=version,
        )
    except Exception as exc:  # noqa: BLE001
        return ViewerStartupResult(False, "error", f"Error inesperado al iniciar CCTV Viewer: {exc}")
