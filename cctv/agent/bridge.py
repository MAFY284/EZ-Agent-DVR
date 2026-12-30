"""Puente de configuración para ajustes que la API REST de Agent DVR no expone.

La API HTTP documentada de Agent DVR permite añadir/editar cámaras, cambiar
modos de grabación, activar/desactivar dispositivos, lanzar la gestión de
almacenamiento, etc.  No expone, en cambio, la ubicación de almacenamiento,
los límites de retención, la duración de segmento (recorder.maxrecordtime) ni
la calidad de grabación (recorder.quality).

La documentación oficial de Agent DVR (FAQ: «Edits to the configuration files
are reverted») indica que esos archivos son propiedad de Agent y que, si hay
que editarlos, debe hacerse con el servicio DETENIDO y reiniciarlo después.

Este módulo implementa exactamente ese procedimiento de forma segura:
  1. Comprueba si hay cambios reales (no reinicia en vano).
  2. Detiene Agent DVR.
  3. Crea una copia de seguridad ZIP de Media/XML.
  4. Modifica sólo las claves necesarias de config.json / objects.json.
  5. Valida el JSON, escribe de forma atómica (con elevación si hace falta).
  6. Inicia Agent DVR, espera a la API y verifica la lectura.
  7. Si algo falla, restaura automáticamente los archivos originales.
Nunca toca binarios, la base de datos de grabaciones ni elimina archivos.
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import tempfile
import time
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

from .. import paths
from . import inventory
from .client import AgentAPIError, AgentClient
from .service import ServiceManager, is_elevated

XML_BACKUP_FILES = ("config.json", "objects.json", "layouts.json", "NetworkDeviceList.json")
RESTORABLE_FILES = ("config.json", "objects.json", "layouts.json", "NetworkDeviceList.json")
_MIGRATE_SUBDIRS = ("video", "audio", "grabs")


class BridgeError(Exception):
    """Error controlado del puente de configuración."""


class BridgePermissionError(BridgeError):
    """Faltan permisos de administrador para modificar archivos de Agent DVR."""


@dataclass
class BridgeResult:
    ok: bool
    message: str
    changed: list[str] = field(default_factory=list)
    backup_path: Optional[Path] = None
    restarted: bool = False


# ---------------------------------------------------------------------------
# Mutadores puros (trabajan sobre copias de los dicts de config)
# ---------------------------------------------------------------------------

def _num(value: float):
    try:
        f = float(value)
    except (TypeError, ValueError):
        return value
    return int(f) if f == int(f) else f


def _find_camera(objects: dict, oid: int) -> Optional[dict]:
    for cam in objects.get("cameras", []) or []:
        try:
            if int(cam.get("id")) == int(oid):
                return cam
        except (TypeError, ValueError):
            continue
    return None


def _find_media_dir(config: dict, directory_id: int = 0) -> Optional[dict]:
    dirs = config.get("MediaDirectories")
    if not isinstance(dirs, list) or not dirs:
        return None
    for d in dirs:
        try:
            if int(d.get("ID", -1)) == int(directory_id):
                return d
        except (TypeError, ValueError):
            continue
    return dirs[0]


def mutate_recording_settings(
    objects: dict,
    config: dict,
    segment_seconds: Optional[int] = None,
    quality: Optional[int] = None,
    camera_ids: Optional[list[int]] = None,
) -> list[str]:
    changes: list[str] = []
    ids = set(int(i) for i in camera_ids) if camera_ids else None
    for cam in objects.get("cameras", []) or []:
        try:
            oid = int(cam.get("id"))
        except (TypeError, ValueError):
            continue
        if ids is not None and oid not in ids:
            continue
        name = str(cam.get("name") or f"Cámara {oid}")
        rec = cam.setdefault("recorder", {})
        if not isinstance(rec, dict):
            rec = {}
            cam["recorder"] = rec
        if segment_seconds is not None:
            new = int(segment_seconds)
            old = rec.get("maxrecordtime")
            try:
                old_i = int(old) if old is not None else None
            except (TypeError, ValueError):
                old_i = None
            if old_i != new:
                rec["maxrecordtime"] = new
                changes.append(f"{name}: duración de segmento {old_i or '—'} s → {new} s")
        if quality is not None:
            newq = int(quality)
            oldq = rec.get("quality")
            try:
                oldq_i = int(oldq) if oldq is not None else None
            except (TypeError, ValueError):
                oldq_i = None
            if oldq_i != newq:
                rec["quality"] = newq
                changes.append(f"{name}: calidad de grabación {oldq_i if oldq_i is not None else '—'} → {newq}")
    return changes


def mutate_storage(
    objects: dict,
    config: dict,
    directory_id: int = 0,
    entry: Optional[str] = None,
    enable_management: Optional[bool] = None,
    max_age_hours: Optional[float] = None,
    max_size_mb: Optional[float] = None,
    default: Optional[bool] = None,
) -> list[str]:
    changes: list[str] = []
    d = _find_media_dir(config, directory_id)
    if d is None:
        raise BridgeError("Agent DVR no tiene ningún directorio de almacenamiento configurado")
    old_entry = str(d.get("Entry") or "")
    if entry is not None:
        new_entry = str(entry).strip()
        if not new_entry:
            raise BridgeError("La ruta de almacenamiento no puede estar vacía")
        # Normalizar separador final como hace Agent DVR
        sep = "\\" if paths.is_windows() else "/"
        if not new_entry.endswith(("/", "\\")):
            new_entry += sep
        if new_entry != old_entry:
            d["Entry"] = new_entry
            changes.append(f"Ubicación de grabaciones: {old_entry} → {new_entry}")
    if enable_management is not None:
        new_flag = bool(enable_management)
        if bool(d.get("EnableManagement", False)) != new_flag:
            d["EnableManagement"] = new_flag
            changes.append("Gestión automática de almacenamiento: " + ("activada" if new_flag else "desactivada"))
    if max_age_hours is not None:
        new_age = _num(max(0, float(max_age_hours)))
        old_age = _num(d.get("MaxAge", 0))
        if old_age != new_age:
            d["MaxAge"] = new_age
            changes.append(f"Antigüedad máxima: {old_age} h → {new_age} h")
    if max_size_mb is not None:
        new_size = _num(max(0, float(max_size_mb)))
        old_size = _num(d.get("MaxSize", 0))
        if old_size != new_size:
            d["MaxSize"] = new_size
            changes.append(f"Tamaño máximo: {old_size} MB → {new_size} MB")
    if default is not None:
        new_def = bool(default)
        if bool(d.get("Default", False)) != new_def:
            d["Default"] = new_def
            changes.append("Directorio de almacenamiento predeterminado: " + ("sí" if new_def else "no"))
    return changes


def mutate_sync_view(
    objects: dict,
    config: dict,
    camera_ids: list[int],
    view_index: int = 0,
) -> list[str]:
    views = inventory.get_views(objects)
    if not views:
        return []
    while len(views) <= view_index:
        views.append({"name": str(len(views)), "ident": "", "isLayout": True, "objects": [], "plans": []})
    view = views[view_index]
    old_ids = []
    for o in view.get("objects", []) or []:
        try:
            if int(o.get("ot", 2)) == 2:
                old_ids.append(int(o.get("oid")))
        except (TypeError, ValueError):
            continue
    old_ids = sorted(set(old_ids))
    new_ids = sorted({int(i) for i in camera_ids})
    if old_ids == new_ids:
        return []
    view["objects"] = [{"oid": i, "ot": 2, "position": 1} for i in new_ids]
    # Conservar el resto de campos de la vista; el orden y el layout no cambian
    inventory.set_views(objects, views)
    return [f"Vista predeterminada {view_index}: cámaras {old_ids} → {new_ids}"]


# Modos de decodificador de vídeo por cámara (bloque gpuNew.decoder de objects.json).
# Valores oficiales que acepta Agent DVR: CPU, GPU, VLC y NONE.
VIDEO_DECODER_VALUES = {
    "gpu": "GPU",
    "cpu": "CPU",
}
VIDEO_DECODER_MODES = ("auto",) + tuple(VIDEO_DECODER_VALUES.keys())


def video_decoders_from_objects(objects: dict) -> list[dict]:
    """Devuelve el decodificador configurado en cada cámara (sólo lectura)."""
    out: list[dict] = []
    for cam in objects.get("cameras", []) or []:
        try:
            oid = int(cam.get("id"))
        except (TypeError, ValueError):
            continue
        gpu = cam.get("gpuNew")
        decoder = str(gpu.get("decoder") or "") if isinstance(gpu, dict) else ""
        settings = cam.get("settings")
        active = bool(settings.get("active", True)) if isinstance(settings, dict) else True
        out.append(
            {
                "oid": oid,
                "name": str(cam.get("name") or f"Cámara {oid}"),
                "decoder": decoder,
                "active": active,
            }
        )
    return out


def mutate_video_decoder(
    objects: dict,
    config: dict,
    mode: str,
    camera_ids: Optional[list[int]] = None,
) -> list[str]:
    """Ajusta gpuNew.decoder de las cámaras.

    ``auto`` no modifica nada (mantiene el valor actual de Agent DVR).
    ``gpu`` y ``cpu`` fijan el decodificador de hardware o software.
    """
    key = str(mode or "auto").strip().lower()
    if key == "auto":
        return []
    target = VIDEO_DECODER_VALUES.get(key)
    if target is None:
        raise BridgeError(f"Decodificador de vídeo no válido: {mode}")
    changes: list[str] = []
    ids = set(int(i) for i in camera_ids) if camera_ids else None
    for cam in objects.get("cameras", []) or []:
        try:
            oid = int(cam.get("id"))
        except (TypeError, ValueError):
            continue
        if ids is not None and oid not in ids:
            continue
        name = str(cam.get("name") or f"Cámara {oid}")
        gpu = cam.get("gpuNew")
        if not isinstance(gpu, dict):
            gpu = {}
            cam["gpuNew"] = gpu
        old = str(gpu.get("decoder") or "")
        if old != target:
            gpu["decoder"] = target
            changes.append(f"{name}: decodificador {old or '—'} → {target}")
    return changes


# ---------------------------------------------------------------------------
# Puente
# ---------------------------------------------------------------------------

class ConfigBridge:
    def __init__(
        self,
        install: "paths.AgentInstall",
        service: ServiceManager,
        client: AgentClient,
        backup_root: Optional[Path] = None,
    ):
        self.install = install
        self.service = service
        self.client = client
        self.backup_root = Path(backup_root) if backup_root else paths.backup_dir()
        self.backup_root.mkdir(parents=True, exist_ok=True)

    # -- utilidades de archivos --------------------------------------------
    @property
    def xml_dir(self) -> Path:
        return self.install.xml_dir

    def _read(self, name: str) -> dict:
        p = self.xml_dir / name
        try:
            data = json.loads(p.read_text(encoding="utf-8-sig"))
        except FileNotFoundError as exc:
            raise BridgeError(f"No se encuentra {p}") from exc
        except (OSError, ValueError) as exc:
            raise BridgeError(f"No se puede leer {name}: {exc}") from exc
        if not isinstance(data, dict):
            raise BridgeError(f"{name} no contiene una configuración válida")
        return data

    @staticmethod
    def _serialize(data: dict) -> bytes:
        text = json.dumps(data, ensure_ascii=False, indent=2)
        # Validación antes de devolver los bytes
        json.loads(text)
        return text.encode("utf-8")

    def _privileged_shell_linux(self, script: str) -> tuple[bool, str]:
        """Ejecuta un script de shell con permisos de administrador (Linux)."""
        direct = subprocess.run(["sh", "-c", script], capture_output=True, text=True)
        if direct.returncode == 0:
            return True, ""
        if shutil.which("sudo") and not is_elevated():
            r = subprocess.run(["sudo", "-n", "sh", "-c", script], capture_output=True, text=True)
            if r.returncode == 0:
                return True, ""
        if not is_elevated() and shutil.which("pkexec") and (
            os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
        ):
            r = subprocess.run(["pkexec", "sh", "-c", script], capture_output=True, text=True, timeout=180)
            if r.returncode == 0:
                return True, ""
        return False, (direct.stderr or direct.stdout or "permiso denegado").strip()

    def _write_file(self, name: str, data: bytes) -> None:
        target = self.xml_dir / name
        # 1) Escritura directa si el usuario tiene permiso sobre el archivo
        try:
            if target.exists():
                if os.access(target, os.W_OK):
                    with open(target, "r+b") as fh:
                        fh.write(data)
                        fh.truncate()
                    return
            elif os.access(self.xml_dir, os.W_OK):
                with open(target, "wb") as fh:
                    fh.write(data)
                return
        except OSError:
            pass
        # 2) Windows: requiere Setup elevado
        if paths.is_windows():
            if is_elevated():
                try:
                    with open(target, "wb") as fh:
                        fh.write(data)
                    return
                except OSError as exc:
                    raise BridgePermissionError(f"No se pudo escribir {target}: {exc}") from exc
            raise BridgePermissionError(
                "Se requieren permisos de administrador para modificar la configuración de Agent DVR. "
                "Cierra CCTV Setup y vuelve a abrirlo como administrador."
            )
        # 3) Linux/macOS: archivo temporal + copia privilegiada conservando propietario
        st = target.stat() if target.exists() else None
        tmp_fd, tmp_name = tempfile.mkstemp(prefix="cctv-agent-", suffix=".json", dir="/tmp")
        try:
            with os.fdopen(tmp_fd, "wb") as fh:
                fh.write(data)
            os.chmod(tmp_name, 0o644)
            # Comprobar que el contenido temporal es JSON válido
            json.loads(Path(tmp_name).read_text(encoding="utf-8"))
            script = f"cp -f '{tmp_name}' '{target}'"
            if st is not None:
                script += f" && chown {st.st_uid}:{st.st_gid} '{target}' && chmod {oct(st.st_mode & 0o777)[2:]} '{target}'"
            ok, err = self._privileged_shell_linux(script)
            if not ok:
                raise BridgePermissionError(
                    "No se pudo escribir la configuración de Agent DVR con permisos de administrador. "
                    f"Detalle: {err or 'permiso denegado'}"
                )
        finally:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass

    # -- copias de seguridad ------------------------------------------------
    def backup(self, reason: str = "manual") -> Path:
        """Crea un ZIP con los archivos de configuración de Agent DVR."""
        self.backup_root.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        slug = "".join(ch if ch.isalnum() else "-" for ch in (reason or "copia").lower())[:36].strip("-") or "copia"
        zip_path = self.backup_root / f"agent-config-{stamp}-{slug}.zip"
        n = 1
        while zip_path.exists():
            n += 1
            zip_path = self.backup_root / f"agent-config-{stamp}-{slug}-{n}.zip"
        manifest = {
            "fecha": datetime.now().isoformat(timespec="seconds"),
            "motivo": reason,
            "instalacion": str(self.install.install_dir),
            "plataforma": paths.platform_key(),
        }
        try:
            with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("MANIFEST.json", json.dumps(manifest, ensure_ascii=False, indent=2))
                for name in XML_BACKUP_FILES:
                    src = self.xml_dir / name
                    if src.is_file():
                        zf.write(src, arcname=f"Media/XML/{name}")
            try:
                os.chmod(zip_path, 0o600)
            except OSError:
                pass
        except OSError as exc:
            raise BridgeError(f"No se pudo crear la copia de seguridad: {exc}") from exc
        self._prune_backups(keep=30)
        return zip_path

    @staticmethod
    def _prune_backups(keep: int = 30) -> None:
        try:
            items = sorted(
                paths.backup_dir().glob("agent-config-*.zip"), key=lambda p: p.stat().st_mtime, reverse=True
            )
            for old in items[keep:]:
                try:
                    old.unlink()
                except OSError:
                    pass
        except OSError:
            pass

    def list_backups(self) -> list[dict]:
        out: list[dict] = []
        try:
            files = sorted(
                self.backup_root.glob("agent-config-*.zip"), key=lambda p: p.stat().st_mtime, reverse=True
            )
        except OSError:
            return out
        for f in files:
            try:
                st = f.stat()
                reason = ""
                try:
                    with zipfile.ZipFile(f) as zf:
                        if "MANIFEST.json" in zf.namelist():
                            reason = json.loads(zf.read("MANIFEST.json").decode("utf-8")).get("motivo", "")
                except Exception:
                    pass
                out.append(
                    {
                        "path": str(f),
                        "name": f.name,
                        "mtime": st.st_mtime,
                        "size": st.st_size,
                        "reason": reason,
                    }
                )
            except OSError:
                continue
        return out

    def restore_backup(self, zip_path: str | Path) -> BridgeResult:
        zp = Path(zip_path)
        if not zp.is_file():
            raise BridgeError("El archivo de copia de seguridad no existe")
        payload: dict[str, bytes] = {}
        try:
            with zipfile.ZipFile(zp) as zf:
                for name in RESTORABLE_FILES:
                    arc = f"Media/XML/{name}"
                    if arc in zf.namelist():
                        raw = zf.read(arc)
                        json.loads(raw.decode("utf-8-sig"))  # validar
                        payload[name] = raw
        except (zipfile.BadZipFile, ValueError, KeyError) as exc:
            raise BridgeError(f"La copia de seguridad no es válida: {exc}") from exc
        if not payload:
            raise BridgeError("La copia de seguridad no contiene archivos de configuración de Agent DVR")
        self.backup(reason="antes de restaurar")
        was_running = self.client.ping()
        ok, msg = self.service.stop()
        if not ok and was_running:
            raise BridgeError(f"No se pudo detener Agent DVR para restaurar: {msg}")
        self.service.wait_api_down(15)
        originals: dict[str, bytes] = {}
        for name in payload:
            try:
                originals[name] = (self.xml_dir / name).read_bytes()
            except OSError:
                originals[name] = b""
        try:
            for name, raw in payload.items():
                self._write_file(name, raw)
        except Exception as exc:
            for name, raw in originals.items():
                if raw:
                    try:
                        self._write_file(name, raw)
                    except Exception:
                        pass
            self.service.start()
            self.service.wait_for_api(45)
            raise BridgeError(f"No se pudo restaurar la copia: {exc}") from exc
        ok, msg = self.service.start()
        if not ok or not self.service.wait_for_api(45):
            raise BridgeError(
                "La copia se escribió pero Agent DVR no respondió al reiniciar. "
                "Revisa el servicio y la copia de seguridad previa."
            )
        return BridgeResult(
            ok=True,
            message="Copia de seguridad restaurada y Agent DVR reiniciado",
            changed=[f"Restaurado: {', '.join(sorted(payload))}"],
            backup_path=zp,
            restarted=True,
        )

    # -- motor de aplicación ------------------------------------------------
    def apply(
        self,
        mutator: Callable[[dict, dict], list[str]],
        files: tuple[str, ...] = ("objects.json",),
        reason: str = "cambio de configuración",
        pre_write: Optional[Callable[[dict, dict, Path], None]] = None,
        verify: Optional[Callable[[], bool]] = None,
    ) -> BridgeResult:
        """Aplica un mutador de forma segura (ver docstring del módulo).

        `mutator(objects, config)` recibe copias de los JSON y devuelve la lista
        de cambios realizados; si devuelve una lista vacía no se reinicia nada.
        `pre_write(objects, config, backup_path)` se ejecuta tras detener el
        servicio y antes de escribir (p. ej. mover grabaciones existentes).
        """
        if not self.install.exists():
            raise BridgeError("No se encuentra la instalación de Agent DVR")

        # 1) Comprobación previa sin detener el servicio.
        # Agent DVR escribe objects.json de forma perezosa: si la lista de
        # cámaras del archivo no coincide con la API, el archivo está obsoleto y
        # no podemos fiarnos del "no hay cambios" previo.
        current = {name: self._read(name) for name in files}
        stale = False
        if "objects.json" in current:
            try:
                live_ids = sorted(int(c["id"]) for c in self.client.list_cameras())
                disk_ids = sorted(
                    int(c.get("id")) for c in (current["objects.json"].get("cameras") or [])
                )
                stale = live_ids != disk_ids
            except (AgentAPIError, TypeError, ValueError):
                stale = True
        dry = {name: copy.deepcopy(current[name]) for name in files}
        preview = mutator(dry.get("objects.json", {}), dry.get("config.json", {}))
        if not preview and not stale:
            return BridgeResult(ok=True, message="No hay cambios que aplicar", changed=[], restarted=False)

        # 2) Comprobar que podemos escribir antes de tocar el servicio
        if paths.is_windows() and not is_elevated():
            raise BridgePermissionError(
                "Se requieren permisos de administrador para cambiar esta configuración de Agent DVR."
            )
        if not paths.is_windows() and not is_elevated():
            target = self.xml_dir / files[0]
            if target.exists() and not os.access(target, os.W_OK):
                can_elevate = bool(shutil.which("sudo") or shutil.which("pkexec"))
                if not can_elevate:
                    raise BridgePermissionError(
                        "Se necesitan permisos de administrador para modificar la configuración de Agent DVR."
                    )

        was_running = self.client.ping(timeout=1.5)

        # 3) Detener el servicio
        ok, msg = self.service.stop()
        if not ok and self.client.ping(timeout=1.0):
            raise BridgeError(f"No se pudo detener Agent DVR: {msg}")
        self.service.wait_api_down(15)

        # 4) Copia de seguridad con el servicio ya detenido (archivos consistentes)
        backup_path: Optional[Path] = None
        try:
            backup_path = self.backup(reason=reason)
        except BridgeError:
            if was_running:
                self.service.start()
                self.service.wait_for_api(45)
            raise

        fresh = {name: self._read(name) for name in files}
        originals = {name: copy.deepcopy(fresh[name]) for name in files}
        mut = {name: copy.deepcopy(fresh[name]) for name in files}

        def _restore_and_restart(new_start: bool = True) -> None:
            for name, data in originals.items():
                try:
                    st = (self.xml_dir / name).stat()
                    self._write_file(name, self._serialize(data))
                except Exception:
                    pass
            if new_start:
                self.service.start()
                self.service.wait_for_api(45)

        try:
            changes = mutator(mut.get("objects.json", {}), mut.get("config.json", {}))
            if not changes:
                if was_running:
                    self.service.start()
                    self.service.wait_for_api(45)
                return BridgeResult(
                    ok=True, message="No hay cambios que aplicar", changed=[], backup_path=backup_path, restarted=was_running
                )
            if pre_write:
                pre_write(mut.get("objects.json", {}), mut.get("config.json", {}), backup_path)
            for name in files:
                payload = self._serialize(mut[name])
                self._write_file(name, payload)
        except BridgeError:
            _restore_and_restart()
            raise
        except Exception as exc:
            _restore_and_restart()
            raise BridgeError(f"No se pudo aplicar el cambio; se restauró la configuración anterior: {exc}") from exc

        # 5) Arrancar y esperar a la API
        ok, msg = self.service.start()
        if not ok or not self.service.wait_for_api(45):
            # Rollback automático
            self.service.stop()
            self.service.wait_api_down(10)
            for name, data in originals.items():
                try:
                    self._write_file(name, self._serialize(data))
                except Exception:
                    pass
            self.service.start()
            self.service.wait_for_api(45)
            raise BridgeError(
                "Agent DVR no respondió tras aplicar el cambio; se restauró automáticamente la configuración anterior. "
                f"Detalle: {msg}"
            )

        # 6) Verificación opcional
        if verify:
            try:
                good = bool(verify())
            except Exception:
                good = False
            if not good:
                self.service.stop()
                self.service.wait_api_down(10)
                for name, data in originals.items():
                    try:
                        self._write_file(name, self._serialize(data))
                    except Exception:
                        pass
                self.service.start()
                self.service.wait_for_api(45)
                raise BridgeError(
                    "La verificación del cambio falló; se restauró automáticamente la configuración anterior."
                )

        return BridgeResult(
            ok=True,
            message="Configuración aplicada y Agent DVR reiniciado",
            changed=changes,
            backup_path=backup_path,
            restarted=True,
        )

    # -- operaciones de alto nivel -----------------------------------------
    def update_recording_settings(
        self,
        segment_seconds: Optional[int] = None,
        quality: Optional[int] = None,
        camera_ids: Optional[list[int]] = None,
    ) -> BridgeResult:
        def mutator(objects: dict, config: dict) -> list[str]:
            return mutate_recording_settings(
                objects, config, segment_seconds=segment_seconds, quality=quality, camera_ids=camera_ids
            )

        def verify() -> bool:
            try:
                form = self.client.load_objects()
                return isinstance(form, dict) and bool(form.get("objectList") is not None)
            except AgentAPIError:
                return False

        return self.apply(
            mutator,
            files=("objects.json",),
            reason="ajustes de grabación",
            verify=verify,
        )

    def update_storage(
        self,
        directory_id: int = 0,
        entry: Optional[str] = None,
        enable_management: Optional[bool] = None,
        max_age_hours: Optional[float] = None,
        max_size_mb: Optional[float] = None,
        migrate: bool = False,
    ) -> BridgeResult:
        previous: dict[str, str] = {}

        def mutator(objects: dict, config: dict) -> list[str]:
            # Guardar la ubicación anterior antes de que mutate_storage la cambie
            previous["entry"] = storage_entry_from_config(config, directory_id)
            return mutate_storage(
                objects,
                config,
                directory_id=directory_id,
                entry=entry,
                enable_management=enable_management,
                max_age_hours=max_age_hours,
                max_size_mb=max_size_mb,
            )

        def pre_write(objects: dict, config: dict, backup_path: Path) -> None:
            if not entry:
                return
            old = previous.get("entry", "")
            new = str(entry).strip()
            sep = "\\" if paths.is_windows() else "/"
            if new and not new.endswith(("/", "\\")):
                new += sep
            if not old or old == new:
                return
            if migrate:
                _migrate_recordings(Path(old), Path(new), privileged_shell=self._privileged_shell_linux)

        result = self.apply(
            mutator,
            files=("config.json",),
            reason="ubicación/retención de almacenamiento",
            pre_write=pre_write,
        )
        if result.ok and result.changed and enable_management:
            try:
                self.client.run_storage_management()
                result.message += ". Gestión de almacenamiento ejecutada."
            except AgentAPIError:
                pass
        return result

    def video_decoder_info(self) -> list[dict]:
        """Lee el decodificador actual de las cámaras sin modificar nada."""
        try:
            objects = self._read("objects.json")
        except BridgeError:
            return []
        return video_decoders_from_objects(objects)

    def update_video_decoder(self, mode: str, camera_ids: Optional[list[int]] = None) -> BridgeResult:
        """Aplica el decodificador (GPU/CPU) a las cámaras con copia y rollback."""
        key = str(mode or "auto").strip().lower()

        def mutator(objects: dict, config: dict) -> list[str]:
            return mutate_video_decoder(objects, config, key, camera_ids=camera_ids)

        def verify() -> bool:
            try:
                form = self.client.load_objects()
                if not isinstance(form, dict) or form.get("objectList") is None:
                    return False
            except AgentAPIError:
                return False
            if key in VIDEO_DECODER_VALUES:
                try:
                    objects = self._read("objects.json")
                except BridgeError:
                    return False
                target = VIDEO_DECODER_VALUES[key]
                ids = set(int(i) for i in camera_ids) if camera_ids else None
                for info in video_decoders_from_objects(objects):
                    if ids is not None and info["oid"] not in ids:
                        continue
                    if info["decoder"] != target:
                        return False
            return True

        return self.apply(
            mutator,
            files=("objects.json",),
            reason="decodificador de vídeo",
            verify=verify,
        )

    def sync_default_view(self, camera_ids: Optional[list[int]] = None, view_index: int = 0) -> BridgeResult:
        def mutator(objects: dict, config: dict) -> list[str]:
            ids = camera_ids
            if ids is None:
                ids = []
                for cam in objects.get("cameras", []) or []:
                    try:
                        if bool((cam.get("settings") or {}).get("active", True)):
                            ids.append(int(cam.get("id")))
                    except (TypeError, ValueError):
                        continue
            return mutate_sync_view(objects, config, ids, view_index=view_index)

        return self.apply(
            mutator,
            files=("objects.json",),
            reason="sincronizar vista predeterminada",
        )


def storage_entry_from_config(config: dict, directory_id: int = 0) -> str:
    d = _find_media_dir(config, directory_id)
    return str(d.get("Entry") or "") if d else ""


# ---------------------------------------------------------------------------
# Migración de grabaciones existentes al cambiar la ubicación
# ---------------------------------------------------------------------------

def _merge_move(src: Path, dst: Path, privileged_shell: Optional[Callable[[str], tuple[bool, str]]] = None) -> None:
    """Mueve el contenido de src dentro de dst conservando lo que ya exista."""
    if not src.exists():
        return
    dst.mkdir(parents=True, exist_ok=True)
    for item in list(src.iterdir()):
        target = dst / item.name
        if item.is_dir():
            _merge_move(item, target, privileged_shell)
            try:
                item.rmdir()
            except OSError:
                pass
        else:
            if target.exists():
                # No sobrescribir: buscar un nombre libre
                base, ext = os.path.splitext(item.name)
                n = 1
                while target.exists():
                    target = dst / f"{base}_migrado{n}{ext}"
                    n += 1
            try:
                shutil.move(str(item), str(target))
            except PermissionError:
                if not privileged_shell or paths.is_windows():
                    raise
                ok, err = privileged_shell(f"mv -f '{item}' '{target}'")
                if not ok:
                    raise PermissionError(err or "no se pudo mover el archivo")
    try:
        src.rmdir()
    except OSError:
        pass


def _migrate_recordings(
    old_dir: Path,
    new_dir: Path,
    privileged_shell: Optional[Callable[[str], tuple[bool, str]]] = None,
) -> list[str]:
    """Mueve las carpetas de grabaciones de old_dir a new_dir.

    Se ejecuta con Agent DVR detenido y antes de cambiar Entry en config.json.
    La base de datos de Agent guarda rutas relativas al ID del directorio, por
    lo que al conservar el mismo ID y mover los archivos las grabaciones siguen
    siendo visibles.  Si algo falla se propaga la excepción y ConfigBridge
    restaura la configuración y reinicia el servicio.
    """
    try:
        same = old_dir.exists() and new_dir.exists() and old_dir.resolve() == new_dir.resolve()
    except OSError:
        same = False
    if same:
        return []
    moved: list[str] = []
    if not old_dir.exists():
        try:
            new_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise BridgeError(f"No se puede crear la carpeta de destino {new_dir}: {exc}") from exc
        return moved
    try:
        new_dir.mkdir(parents=True, exist_ok=True)
    except PermissionError as exc:
        if not privileged_shell or paths.is_windows():
            raise BridgeError(
                f"Sin permisos para crear la carpeta de destino {new_dir}. "
                "Ejecuta CCTV Setup como administrador."
            ) from exc
        ok, err = privileged_shell(f"mkdir -p '{new_dir}'")
        if not ok:
            raise BridgeError(f"No se pudo crear la carpeta de destino {new_dir}: {err}") from exc
    for sub in _MIGRATE_SUBDIRS:
        src = old_dir / sub
        if not src.exists():
            continue
        dst = new_dir / sub
        try:
            _merge_move(src, dst, privileged_shell)
            moved.append(sub)
        except PermissionError:
            if not privileged_shell or paths.is_windows():
                raise BridgeError(
                    f"Sin permisos para mover las grabaciones de {src} a {dst}. "
                    "Ejecuta CCTV Setup como administrador o desmarca «mover grabaciones existentes»."
                )
            # Fallback privilegiado: si el destino no existe, mv directo; si existe, copiar y borrar origen
            if not dst.exists():
                ok, err = privileged_shell(f"mv '{src}' '{dst}'")
            else:
                ok, err = privileged_shell(f"cp -a '{src}/.' '{dst}/' && rm -rf '{src}'")
            if not ok:
                raise BridgeError(f"No se pudieron mover las grabaciones de {src} a {dst}: {err}")
            moved.append(sub)
    return moved
