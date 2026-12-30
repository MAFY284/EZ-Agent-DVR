"""Cliente de la API de Agent DVR.

Se usan los endpoints documentados en https://ispysoftware.github.io/Agent_API/
(`/command/<nombre>` y `/q/<nombre>`), más los dos endpoints JSON que usa la
propia interfaz web de Agent DVR para eliminar dispositivos y renderizar
formularios de edición (`/q/deleteobject`, `/q/editobject`, `/q/editstorage`).

Nada de este módulo escribe archivos de Agent DVR.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Optional

import requests


class AgentAPIError(Exception):
    """Error devuelto por Agent DVR o de comunicación con él."""

    def __init__(self, message: str, kind: str = "api", status: Optional[int] = None):
        super().__init__(message)
        self.message = message
        self.kind = kind  # connection | api | http | parse
        self.status = status

    def __str__(self) -> str:
        return self.message


# .NET ticks (100 ns desde 0001-01-01) <-> fecha
_TICKS_EPOCH = 621355968000000000


def ticks_to_datetime(ticks: Any) -> Optional[datetime]:
    try:
        ms = (int(ticks) - _TICKS_EPOCH) // 10000
        return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc).astimezone()
    except (TypeError, ValueError, OSError, OverflowError):
        return None


class AgentClient:
    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8090",
        username: str = "",
        password: str = "",
        timeout: float = 8.0,
    ):
        self.base_url = (base_url or "http://127.0.0.1:8090").rstrip("/")
        self.timeout = float(timeout)
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "CCTVDesktop/1.0"})
        if username:
            self.session.auth = (username, password or "")
        self.verify = False
        try:
            import urllib3

            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        except Exception:
            pass

    # -- genérico -----------------------------------------------------------
    def _request(
        self,
        method: str,
        path: str,
        params: Optional[dict] = None,
        json_body: Any = None,
        timeout: Optional[float] = None,
    ) -> Any:
        url = self.base_url + path
        clean = {k: v for k, v in (params or {}).items() if v is not None}
        try:
            r = self.session.request(
                method.upper(),
                url,
                params=clean,
                json=json_body,
                timeout=timeout or self.timeout,
                verify=self.verify,
            )
        except requests.exceptions.Timeout as exc:
            raise AgentAPIError("Tiempo de espera agotado al contactar con Agent DVR", "connection") from exc
        except requests.exceptions.RequestException as exc:
            raise AgentAPIError(
                "No se puede conectar con Agent DVR. Comprueba que el servicio esté iniciado.",
                "connection",
            ) from exc
        if r.status_code >= 400:
            raise AgentAPIError(
                f"Agent DVR respondió con error HTTP {r.status_code} en {path}", "http", r.status_code
            )
        try:
            return r.json()
        except ValueError as exc:
            raise AgentAPIError("Agent DVR devolvió una respuesta que no es JSON válido", "parse") from exc

    @staticmethod
    def _check(data: Any) -> Any:
        """Convierte las respuestas de error de Agent DVR en AgentAPIError."""
        if isinstance(data, dict):
            if data.get("status") == "Command not found":
                raise AgentAPIError(
                    "Esta versión de Agent DVR no admite el comando solicitado", "api"
                )
            if data.get("error"):
                msg = str(data.get("error"))
                if msg == "Command not found":
                    msg = "Esta versión de Agent DVR no admite el comando solicitado"
                if msg == "System is disarmed":
                    msg = "El sistema está desarmado en Agent DVR"
                raise AgentAPIError(msg, "api")
            if data.get("actionResult") == "error":
                raise AgentAPIError(
                    str(data.get("message") or data.get("error") or "Agent DVR rechazó la operación"),
                    "api",
                )
        return data

    def _command(self, name: str, params: Optional[dict] = None, timeout: Optional[float] = None) -> Any:
        data = self._request("GET", f"/command/{name}", params=params, timeout=timeout)
        return self._check(data)

    def _query(self, name: str, params: Optional[dict] = None, timeout: Optional[float] = None) -> Any:
        data = self._request("GET", f"/q/{name}", params=params, timeout=timeout)
        return self._check(data)

    # -- estado / consultas -------------------------------------------------
    def ping(self, timeout: float = 2.5) -> bool:
        try:
            data = self._request("GET", "/command/ping", timeout=timeout)
            return isinstance(data, dict) and data.get("status") == "ok"
        except AgentAPIError:
            return False

    def get_status(self) -> dict:
        return self._command("getStatus")

    def get_capabilities(self) -> dict:
        return self._command("getCapabilities")

    def get_system_stats(self) -> dict:
        return self._command("getSystemStats")

    def load_objects(self) -> dict:
        """Lista de dispositivos, vistas, directorios y ajustes tal como los ve la web."""
        return self._query("loadobjects")

    def get_object(self, ot: int, oid: int) -> dict:
        return self._command("getObject", {"ot": int(ot), "oid": int(oid)})

    def get_object_status(self, ot: int, oid: int) -> dict:
        return self._query("getobjectstatus", {"ot": int(ot), "oid": int(oid)})

    def get_edit_object_form(self, ot: int, oid: int) -> dict:
        """Formulario de edición de la cámara (sólo lectura de valores actuales)."""
        return self._query("editobject", {"ot": int(ot), "oid": int(oid)})

    def get_edit_storage_form(self, ident: int = 0) -> dict:
        return self._query("editstorage", {"ident": ident})

    # -- dispositivos -------------------------------------------------------
    def add_camera(
        self,
        name: str,
        substream: str = "",
        mainstream: str = "",
        username: str = "",
        password: str = "",
        alerts: Optional[int] = None,
        record: Optional[int] = None,
        resize: Optional[int] = None,
        raw: Optional[int] = None,
        fps: Optional[int] = None,
        recfps: Optional[int] = None,
        notes: Optional[str] = None,
    ) -> int:
        """Añade una cámara IP y devuelve su oid."""
        params: dict[str, Any] = {
            "name": name or "",
            "substream": substream or "",
            "mainstream": mainstream or "",
            "username": username or "",
            "password": password or "",
        }
        for key, val in (
            ("alerts", alerts),
            ("record", record),
            ("resize", resize),
            ("raw", raw),
            ("fps", fps),
            ("recfps", recfps),
            ("notes", notes),
        ):
            if val is not None:
                params[key] = val
        data = self._command("addCamera", params)
        try:
            return int(data.get("oid"))
        except (TypeError, ValueError) as exc:
            raise AgentAPIError("Agent DVR no devolvió el identificador de la cámara creada") from exc

    def edit_camera(
        self,
        oid: int,
        name: str,
        substream: str = "",
        mainstream: str = "",
        username: str = "",
        password: str = "",
        alerts: Optional[int] = None,
        record: Optional[int] = None,
        resize: Optional[int] = None,
        raw: Optional[int] = None,
        fps: Optional[int] = None,
        recfps: Optional[int] = None,
        notes: Optional[str] = None,
    ) -> int:
        """Cambia una cámara existente usando addCamera con ot=2 y oid."""
        params: dict[str, Any] = {
            "ot": 2,
            "oid": int(oid),
            "name": name or "",
            "substream": substream or "",
            "mainstream": mainstream or "",
            "username": username or "",
            "password": password or "",
        }
        for key, val in (
            ("alerts", alerts),
            ("record", record),
            ("resize", resize),
            ("raw", raw),
            ("fps", fps),
            ("recfps", recfps),
            ("notes", notes),
        ):
            if val is not None:
                params[key] = val
        data = self._command("addCamera", params)
        return int(data.get("oid", oid))

    def add_onvif(
        self,
        uri: str,
        name: str = "",
        username: str = "",
        password: str = "",
        substream: Optional[int] = None,
        mainstream: Optional[int] = None,
        alerts: Optional[int] = None,
        record: Optional[int] = None,
        resize: Optional[int] = None,
        raw: Optional[int] = None,
        fps: Optional[int] = None,
        notes: Optional[str] = None,
    ) -> int:
        params: dict[str, Any] = {
            "uri": uri,
            "name": name or "",
            "username": username or "",
            "password": password or "",
        }
        for key, val in (
            ("substream", substream),
            ("mainstream", mainstream),
            ("alerts", alerts),
            ("record", record),
            ("resize", resize),
            ("raw", raw),
            ("fps", fps),
            ("notes", notes),
        ):
            if val is not None:
                params[key] = val
        data = self._command("addOnvif", params)
        try:
            return int(data.get("oid"))
        except (TypeError, ValueError) as exc:
            raise AgentAPIError(
                "Agent DVR no devolvió el identificador de la cámara ONVIF. "
                "Comprueba la dirección ONVIF y las credenciales."
            ) from exc

    def set_uri(self, oid: int, live: Optional[str] = None, record: Optional[str] = None) -> Any:
        params: dict[str, Any] = {"ot": 2, "oid": int(oid)}
        if live is not None:
            params["live"] = live
        if record is not None:
            params["record"] = record
        return self._command("setUri", params)

    def set_name(self, oid: int, name: str) -> Any:
        return self._command("setname", {"ot": 2, "oid": int(oid), "name": name})

    def switch_on(self, oid: int) -> Any:
        return self._command("switchOn", {"ot": 2, "oid": int(oid)})

    def switch_off(self, oid: int) -> Any:
        return self._command("switchOff", {"ot": 2, "oid": int(oid)})

    def delete_object(self, oid: int, ot: int = 2) -> Any:
        """Elimina un dispositivo usando el endpoint JSON de la web de Agent DVR."""
        data = self._request("POST", "/q/deleteobject", params={"ot": int(ot), "oid": int(oid)})
        return self._check(data)

    # -- grabación ----------------------------------------------------------
    def record_constant(self, oid: int) -> Any:
        return self._command("recordConstant", {"ot": 2, "oid": int(oid)})

    def record_on_detect(self, oid: int) -> Any:
        return self._command("recordOnDetectOn", {"ot": 2, "oid": int(oid)})

    def record_on_alert(self, oid: int) -> Any:
        return self._command("recordOnAlertOn", {"ot": 2, "oid": int(oid)})

    def recording_off(self, oid: int) -> Any:
        return self._command("recordingOff", {"ot": 2, "oid": int(oid)})

    def record(self, oid: Optional[int] = None) -> Any:
        params = {"ot": 2, "oid": int(oid)} if oid is not None else None
        return self._command("record", params)

    def record_stop(self, oid: Optional[int] = None) -> Any:
        params = {"ot": 2, "oid": int(oid)} if oid is not None else None
        return self._command("recordStop", params)

    def arm(self) -> Any:
        return self._command("arm")

    def disarm(self) -> Any:
        return self._command("disarm")

    # -- almacenamiento / grabaciones --------------------------------------
    def run_storage_management(self) -> Any:
        return self._command("runStorageMgmt")

    def files_window(
        self,
        objects: list[dict],
        offset: int = 0,
        limit: int = 100,
        win_from_ms: Optional[int] = None,
        win_to_ms: Optional[int] = None,
        ascending: Optional[bool] = None,
    ) -> dict:
        body: dict[str, Any] = {
            "objects": [{"ot": int(o.get("ot", 2)), "oid": int(o["oid"])} for o in objects],
            "offset": int(offset),
            "limit": int(limit),
        }
        if win_from_ms is not None:
            body["winFromMs"] = int(win_from_ms)
        if win_to_ms is not None:
            body["winToMs"] = int(win_to_ms)
        if ascending is not None:
            body["asc"] = bool(ascending)
        data = self._request("POST", "/q/files-window", json_body=body)
        return self._check(data)

    def recording_summary(self, camera_ids: list[int]) -> dict:
        """Total de grabaciones y tamaño acumulado (hasta 500 por consulta)."""
        ids = [int(i) for i in camera_ids]
        if not ids:
            return {"total": 0, "counted": 0, "size": 0, "items": []}
        objs = [{"ot": 2, "oid": i} for i in ids]
        data = self.files_window(objs, limit=500)
        items = data.get("items", []) if isinstance(data, dict) else []
        size = sum(int(it.get("sb", 0) or 0) for it in items)
        return {
            "total": int(data.get("total", len(items)) if isinstance(data, dict) else 0),
            "counted": len(items),
            "size": size,
            "items": items,
        }

    def list_cameras(self) -> list[dict]:
        """Cámaras (ot=2) desde loadobjects, con su estado en vivo."""
        data = self.load_objects()
        return [o for o in data.get("objectList", []) if int(o.get("typeID", 0)) == 2]

    def snapshot(self, oid: int) -> Any:
        return self._command("snapshot", {"ot": 2, "oid": int(oid)})
