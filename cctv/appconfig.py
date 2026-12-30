"""Configuración compartida entre CCTV Setup y CCTV Viewer.

El archivo vive en el directorio compartido de la aplicación (ver paths.py) y
es el único estado propio de CCTV Desktop.  Agent DVR sigue siendo la fuente de
verdad de cámaras y grabaciones: aquí sólo se guardan preferencias, credenciales
cifradas y el espejo de identificadores para que Viewer arranque sin preguntar.
"""
from __future__ import annotations

import copy
import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from . import paths, security
from .version import CONFIG_SCHEMA

# Modos de grabación entendidos por la aplicación
REC_MODES = ("constant", "detect", "manual")
REC_MODE_LABELS = {
    "constant": "Continua 24/7",
    "detect": "Por movimiento",
    "manual": "No grabar (manual)",
}

RETENTION_OPTIONS_DAYS = (1, 3, 7, 15, 30)
SEGMENT_OPTIONS_MIN = (5, 10, 15, 30, 60)
# Calidad de grabación: valor de recorder.quality de Agent DVR (0-10)
QUALITY_OPTIONS = {
    "alta": (8, "Alta"),
    "media": (5, "Media"),
    "baja": (3, "Baja"),
}
QUALITY_TO_LEVEL = {v[0]: k for k, v in QUALITY_OPTIONS.items()}


def _default_config() -> dict:
    return {
        "schema": CONFIG_SCHEMA,
        "configured": False,
        "agent": {
            "install_dir": "",
            "port": 0,
            "base_url": "",
            "host": "127.0.0.1",
            "service_name": "",
        },
        "api_username": "",
        "api_password_enc": "",
        "cameras": [],  # [{"oid": 2, "name": "...", "enabled": true, "source": "rtsp"}]
        "storage": {
            "directory_id": 0,
            "path": "",
            "retention_days": 7,
            "custom_days": 0,
            "max_size_gb": 0,
            "management_enabled": False,
        },
        "recording": {
            "segment_minutes": 15,
            "quality": "media",
            "devices": {},  # {"2": "constant"}
        },
        "viewer": {
            "fullscreen": True,
            "autostart": False,
            "audio": True,
        },
        "video": {
            "decoder": "auto",
        },
        "last_agent_version": "",
        "first_run_done": False,
    }


def _deep_merge(default: dict, data: dict) -> dict:
    out = copy.deepcopy(default)
    for k, v in (data or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


@dataclass
class AppConfig:
    path: Path
    data: dict = field(default_factory=_default_config)
    _api_password: str = ""

    # -- carga / guardado ---------------------------------------------------
    @classmethod
    def load(cls, path: Optional[Path] = None) -> "AppConfig":
        p = Path(path) if path else paths.config_file()
        raw: dict = {}
        if p.is_file():
            try:
                raw = json.loads(p.read_text(encoding="utf-8-sig"))
                if not isinstance(raw, dict):
                    raw = {}
            except (OSError, ValueError):
                raw = {}
        data = _deep_merge(_default_config(), raw)
        cfg = cls(path=p, data=data)
        cfg._api_password = security.unprotect(data.get("api_password_enc", ""))
        return cfg

    def save(self) -> None:
        self.data["schema"] = CONFIG_SCHEMA
        self.data["api_password_enc"] = security.protect(self._api_password)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".config-", suffix=".json", dir=str(self.path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self.data, fh, ensure_ascii=False, indent=2)
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            os.replace(tmp, self.path)
        finally:
            try:
                if os.path.exists(tmp):
                    os.unlink(tmp)
            except OSError:
                pass

    # -- acceso cómodo ------------------------------------------------------
    @property
    def agent(self) -> dict:
        return self.data["agent"]

    @property
    def storage(self) -> dict:
        return self.data["storage"]

    @property
    def recording(self) -> dict:
        return self.data["recording"]

    @property
    def viewer(self) -> dict:
        return self.data["viewer"]

    @property
    def video(self) -> dict:
        return self.data["video"]

    @property
    def cameras(self) -> list[dict]:
        return self.data["cameras"]

    @property
    def api_username(self) -> str:
        return self.data.get("api_username", "") or ""

    @api_username.setter
    def api_username(self, value: str) -> None:
        self.data["api_username"] = (value or "").strip()

    @property
    def api_password(self) -> str:
        return self._api_password

    @api_password.setter
    def api_password(self, value: str) -> None:
        self._api_password = value or ""

    @property
    def base_url(self) -> str:
        a = self.agent
        if a.get("base_url"):
            return str(a["base_url"]).rstrip("/")
        port = int(a.get("port") or 0) or 8090
        host = a.get("host") or "127.0.0.1"
        return f"http://{host}:{port}"

    @property
    def port(self) -> int:
        try:
            return int(self.agent.get("port") or 0)
        except (TypeError, ValueError):
            return 0

    def set_agent_install(self, install: "paths.AgentInstall") -> None:
        self.agent.update(
            {
                "install_dir": str(install.install_dir),
                "port": int(install.port),
                "base_url": install.base_url,
                "host": "127.0.0.1",
                "service_name": install.service_name,
            }
        )

    def apply_detected_agent(self, install: "paths.AgentInstall", keep_port: bool = False) -> None:
        """Actualiza la referencia a Agent DVR respetando un puerto manual."""
        prev_port = self.port
        self.set_agent_install(install)
        if keep_port and prev_port and prev_port != int(install.port):
            self.agent["port"] = prev_port
            host = self.agent.get("host") or "127.0.0.1"
            self.agent["base_url"] = f"http://{host}:{prev_port}"

    # -- espejo de cámaras --------------------------------------------------
    def set_cameras(self, cameras: list[dict]) -> None:
        clean = []
        seen = set()
        for c in sorted(cameras, key=lambda x: int(x.get("oid", 0))):
            oid = int(c.get("oid", 0))
            if oid <= 0 or oid in seen:
                continue
            seen.add(oid)
            clean.append(
                {
                    "oid": oid,
                    "name": str(c.get("name") or f"Cámara {oid}"),
                    "enabled": bool(c.get("enabled", True)),
                    "source": str(c.get("source") or "rtsp"),
                }
            )
        self.data["cameras"] = clean

    def enabled_camera_ids(self) -> list[int]:
        ids = [int(c["oid"]) for c in self.cameras if c.get("enabled", True)]
        return sorted(set(ids))

    def camera_ids(self) -> list[int]:
        return sorted({int(c["oid"]) for c in self.cameras})

    # -- estado -------------------------------------------------------------
    def is_configured(self) -> bool:
        return bool(self.data.get("configured")) and bool(self.agent.get("install_dir"))

    def mark_configured(self) -> None:
        self.data["configured"] = True
        self.data["first_run_done"] = True

    def device_mode(self, oid: int) -> str:
        mode = self.recording.get("devices", {}).get(str(int(oid)))
        return mode if mode in REC_MODES else "detect"

    def set_device_mode(self, oid: int, mode: str) -> None:
        if mode not in REC_MODES:
            mode = "manual"
        self.recording.setdefault("devices", {})[str(int(oid))] = mode
