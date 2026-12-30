"""Lectura (sólo lectura) de la configuración local de Agent DVR.

La API REST de Agent DVR no devuelve todos los campos de configuración de una
cámara (URL RTSP, usuario, carpeta, etc.).  La interfaz web oficial los obtiene
de objects.json/config.json; aquí sólo se leen para mostrarlos y para preparar
cambios controlados por ConfigBridge (que siempre se hacen con el servicio
detenido y con copia de seguridad previa).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from .client import AgentClient
from .rtsp import redact_url


class AgentLocalConfigError(Exception):
    pass


# Valores oficiales de detector.recordmode (vistos en el formulario EditCamera)
RECORDMODE_MANUAL = 2
RECORDMODE_DETECT = 0
RECORDMODE_ALERT = 1
RECORDMODE_DISABLED = 3
RECORDMODE_CONSTANT = 6

MODE_TO_RECORDMODE = {"constant": RECORDMODE_CONSTANT, "detect": RECORDMODE_DETECT, "manual": RECORDMODE_MANUAL}
RECORDMODE_TO_MODE = {
    RECORDMODE_CONSTANT: "constant",
    RECORDMODE_DETECT: "detect",
    RECORDMODE_ALERT: "detect",
    4: "detect",
    5: "detect",
    RECORDMODE_MANUAL: "manual",
    RECORDMODE_DISABLED: "manual",
}


@dataclass
class CameraInfo:
    oid: int
    name: str
    active: bool = True
    source_index: int = 2
    source_kind: str = "rtsp"  # rtsp | onvif | other
    substream: str = ""
    mainstream: str = ""
    videosourcestring: str = ""
    login: str = ""
    password: str = ""
    directory_index: int = 0
    directory: str = ""
    record_mode_raw: int = RECORDMODE_DETECT
    max_record_seconds: int = 900
    quality: int = 5
    storage_mgmt: dict = field(default_factory=dict)
    fps: int = 10
    notes: str = ""
    onvif_ident: str = ""
    raw_record: bool = True

    @property
    def mode(self) -> str:
        return RECORDMODE_TO_MODE.get(int(self.record_mode_raw), "detect")

    @property
    def main_url(self) -> str:
        """URL usada para grabar (flujo principal)."""
        return self.mainstream or self.videosourcestring or self.substream

    @property
    def sub_url(self) -> str:
        """URL usada para visualización en directo (subflujo)."""
        return self.substream or self.mainstream or self.videosourcestring

    def display_url(self) -> str:
        u = self.main_url or self.sub_url
        if self.source_kind == "onvif" and not u:
            return "ONVIF"
        return redact_url(u) if u else "—"


def read_json_file(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            raise AgentLocalConfigError(f"{path.name} no contiene un objeto JSON válido")
        return data
    except FileNotFoundError as exc:
        raise AgentLocalConfigError(f"No se encuentra {path}") from exc
    except (OSError, ValueError) as exc:
        raise AgentLocalConfigError(f"No se puede leer {path.name}: {exc}") from exc


def read_objects(xml_dir: Path) -> dict:
    return read_json_file(Path(xml_dir) / "objects.json")


def read_config(xml_dir: Path) -> dict:
    return read_json_file(Path(xml_dir) / "config.json")


def cameras_from_objects(objects_data: dict) -> list[CameraInfo]:
    out: list[CameraInfo] = []
    for cam in objects_data.get("cameras", []) or []:
        if not isinstance(cam, dict):
            continue
        try:
            oid = int(cam.get("id"))
        except (TypeError, ValueError):
            continue
        s = cam.get("settings", {}) or {}
        d = cam.get("detector", {}) or {}
        r = cam.get("recorder", {}) or {}
        g = cam.get("gpuNew", {}) or {}
        source_index = int(s.get("sourceindex") or 2)
        onvif_ident = str(s.get("onvifident") or "")
        vs = str(s.get("videosourcestring") or "")
        kind = "rtsp"
        if source_index == 9 or onvif_ident or "onvif" in vs.lower():
            kind = "onvif"
        elif source_index not in (1, 2, 9):
            kind = "other"
        try:
            mgmt = dict(s.get("storagemanagement") or {})
        except (TypeError, ValueError):
            mgmt = {}
        out.append(
            CameraInfo(
                oid=oid,
                name=str(cam.get("name") or f"Cámara {oid}"),
                active=bool(s.get("active", True)),
                source_index=source_index,
                source_kind=kind,
                substream=str(s.get("substream") or ""),
                mainstream=str(s.get("mainstream") or ""),
                videosourcestring=vs,
                login=str(s.get("login") or ""),
                password=str(s.get("password") or ""),
                directory_index=int(s.get("directoryIndex") or 0),
                directory=str(cam.get("directory") or ""),
                record_mode_raw=int(d.get("recordmode") if d.get("recordmode") is not None else RECORDMODE_DETECT),
                max_record_seconds=int(r.get("maxrecordtime") or 900),
                quality=int(r.get("quality") if r.get("quality") is not None else 5),
                storage_mgmt=mgmt,
                fps=int(s.get("maxframerate") or 10),
                notes=str(cam.get("notes") or ""),
                onvif_ident=onvif_ident,
                raw_record=str(g.get("encoderMethod") or "Raw Record") == "Raw Record",
            )
        )
    out.sort(key=lambda c: c.oid)
    return out


def cam_to_dict(c: CameraInfo) -> dict:
    return {
        "oid": c.oid,
        "name": c.name,
        "active": c.active,
        "source": c.source_kind,
        "substream": c.substream,
        "mainstream": c.mainstream,
        "login": c.login,
        "directory": c.directory,
        "mode": c.mode,
        "max_record_seconds": c.max_record_seconds,
        "quality": c.quality,
    }


def cameras_view(
    client: AgentClient,
    xml_dir: Optional[Path] = None,
    extra_infos: Optional[dict[int, CameraInfo]] = None,
) -> list[dict]:
    """Combina el estado en vivo de la API con los datos locales de configuración.

    `extra_infos` permite superponer datos recién guardados vía API cuando
    Agent DVR todavía no ha volcado objects.json a disco (lo hace de forma
    perezosa).  En cuanto el XML contiene la cámara, el XML tiene prioridad.
    """
    live = {int(c["id"]): c for c in client.list_cameras()}
    local: dict[int, CameraInfo] = {}
    if xml_dir is not None:
        try:
            local = {c.oid: c for c in cameras_from_objects(read_objects(xml_dir))}
        except AgentLocalConfigError:
            local = {}
    for oid, info in (extra_infos or {}).items():
        if oid not in local:
            local[oid] = info
    out: list[dict] = []
    for oid in sorted(set(live) | set(local)):
        info = local.get(oid)
        lv = live.get(oid, {})
        data = lv.get("data", {}) if isinstance(lv, dict) else {}
        d = cam_to_dict(info) if info else {"oid": oid, "name": lv.get("name", f"Cámara {oid}")}
        d.update(
            {
                "name": lv.get("name") or d.get("name") or f"Cámara {oid}",
                "online": bool(data.get("online")),
                "connected": bool(data.get("connected")),
                "connecting": bool(data.get("connecting")),
                "recording": bool(data.get("recording")),
                "recordModeRaw": data.get("recordMode"),
                "width": data.get("width"),
                "height": data.get("height"),
                "error": str(data.get("error") or ""),
                "sourcetype": str(data.get("sourcetype") or ""),
            }
        )
        if info is not None:
            d["display_url"] = info.display_url()
            d["active"] = info.active
        else:
            d["display_url"] = "—"
        out.append(d)
    return out


def storage_from_form(form: dict) -> dict:
    """Extrae los valores actuales del formulario oficial EditStorage."""
    out: dict[str, Any] = {}
    for sec in form.get("sections", []) or []:
        for it in sec.get("items", []) or []:
            b = it.get("bindto")
            if b:
                out[b] = it.get("value")
    return out


def storage_from_config(config_data: dict, directory_id: int = 0) -> dict:
    dirs = config_data.get("MediaDirectories", []) or []
    chosen = None
    for d in dirs:
        try:
            if int(d.get("ID", -1)) == int(directory_id):
                chosen = d
                break
        except (TypeError, ValueError):
            continue
    if chosen is None and dirs:
        chosen = dirs[0]
    if chosen is None:
        return {
            "ID": 0,
            "Entry": "",
            "EnableManagement": False,
            "MaxSize": 0,
            "MaxAge": 0,
            "Default": True,
            "ArchiveDirectory": "",
        }
    return {
        "ID": int(chosen.get("ID", 0) or 0),
        "Entry": str(chosen.get("Entry") or ""),
        "EnableManagement": bool(chosen.get("EnableManagement", False)),
        "MaxSize": float(chosen.get("MaxSize") or 0),
        "MaxAge": float(chosen.get("MaxAge") or 0),
        "Default": bool(chosen.get("Default", False)),
        "ArchiveDirectory": str(chosen.get("ArchiveDirectory") or chosen.get("ArchiveDirectoryNew") or ""),
    }


def storage_info(client: AgentClient, xml_dir: Optional[Path] = None, directory_id: int = 0) -> dict:
    """Ubicación de almacenamiento activa: API (directorios) + formulario + disco."""
    info: dict[str, Any] = {
        "id": directory_id,
        "path": "",
        "management": False,
        "max_age_hours": 0,
        "max_size_mb": 0,
        "summary": "",
    }
    try:
        objs = client.load_objects()
        for d in objs.get("directories", []) or []:
            try:
                if int(d.get("ID", 0)) == int(directory_id):
                    info["path"] = str(d.get("entry") or "")
                    summary = str(d.get("dir") or "")
                    if summary.strip().lower() == "storage management disabled":
                        summary = "Gestión automática de almacenamiento desactivada"
                    info["summary"] = summary
                    break
            except (TypeError, ValueError):
                continue
    except Exception:
        pass
    try:
        form = client.get_edit_storage_form(directory_id)
        vals = storage_from_form(form)
        if not info["path"]:
            info["path"] = str(vals.get("Entry") or "")
        info["management"] = bool(vals.get("EnableManagement", False))
        info["max_age_hours"] = float(vals.get("MaxAge") or 0)
        info["max_size_mb"] = float(vals.get("MaxSize") or 0)
    except Exception:
        pass
    if not info["path"] and xml_dir is not None:
        try:
            st = storage_from_config(read_config(xml_dir), directory_id)
            info["path"] = st["Entry"]
            info["management"] = st["EnableManagement"]
            info["max_age_hours"] = st["MaxAge"]
            info["max_size_mb"] = st["MaxSize"]
        except AgentLocalConfigError:
            pass
    return info


# -- vistas guardadas ------------------------------------------------------

def _user_settings_entries(objects_data: dict) -> list:
    us = objects_data.get("UserSettings")
    if isinstance(us, str):
        try:
            us = json.loads(us)
        except ValueError:
            return []
    if isinstance(us, dict):
        entries = us.get("entries")
        if isinstance(entries, list):
            return entries
    return []


def get_views(objects_data: dict) -> list[dict]:
    for entry in _user_settings_entries(objects_data):
        if not isinstance(entry, dict):
            continue
        views = entry.get("Views")
        if isinstance(views, str):
            try:
                views = json.loads(views)
            except ValueError:
                continue
        if isinstance(views, list):
            return views
    return []


def set_views(objects_data: dict, views: list[dict]) -> bool:
    """Escribe la lista de vistas en la primera entrada de UserSettings."""
    entries = _user_settings_entries(objects_data)
    for entry in entries:
        if isinstance(entry, dict):
            raw = entry.get("Views")
            if isinstance(raw, list) or (isinstance(raw, str) and raw.strip()):
                entry["Views"] = json.dumps(views)
                return True
    us = objects_data.get("UserSettings")
    if isinstance(us, str):
        try:
            us = json.loads(us)
        except ValueError:
            us = {}
    if not isinstance(us, dict):
        us = {}
    us["entries"] = us.get("entries") if isinstance(us.get("entries"), list) else []
    us["entries"].append({"userident": "", "Views": json.dumps(views)})
    objects_data["UserSettings"] = us
    return True


def view_camera_ids(objects_data: dict, view_index: int = 0) -> list[int]:
    views = get_views(objects_data)
    if view_index < 0 or view_index >= len(views):
        return []
    out = []
    for o in views[view_index].get("objects", []) or []:
        try:
            if int(o.get("ot", 2)) == 2:
                out.append(int(o.get("oid")))
        except (TypeError, ValueError):
            continue
    return sorted(set(out))


# -- valores por defecto de grabación --------------------------------------

def recording_defaults(cameras: list[CameraInfo]) -> dict:
    segs = [int(c.max_record_seconds) for c in cameras if c.max_record_seconds]
    seg = 900
    if segs:
        counts: dict[int, int] = {}
        for s in segs:
            counts[s] = counts.get(s, 0) + 1
        seg = max(counts.items(), key=lambda kv: (kv[1], -kv[0]))[0]
    quals = [int(c.quality) for c in cameras]
    q = 5
    if quals:
        counts = {}
        for v in quals:
            counts[v] = counts.get(v, 0) + 1
        q = max(counts.items(), key=lambda kv: (kv[1], -kv[0]))[0]
    return {"max_record_seconds": seg, "segment_minutes": max(1, round(seg / 60)), "quality": q}
