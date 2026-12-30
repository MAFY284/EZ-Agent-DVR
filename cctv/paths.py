"""Detección de rutas y particularidades de cada plataforma.

Windows 10/11 es la plataforma principal de destino; Linux se mantiene como
entorno de desarrollo y soporte adicional.  Nada aquí asume rutas de Linux en
Windows ni viceversa: cada plataforma tiene sus propias candidatas y su propio
mecanismo de servicio (ver cctv.agent.service).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

from .version import APP_NAME, APP_VERSION


# ---------------------------------------------------------------------------
# Plataforma
# ---------------------------------------------------------------------------

def platform_key() -> str:
    if sys.platform.startswith("win"):
        return "windows"
    if sys.platform == "darwin":
        return "darwin"
    return "linux"


def is_windows() -> bool:
    return platform_key() == "windows"


def is_linux() -> bool:
    return platform_key() == "linux"


def platform_label() -> str:
    return {"windows": "Windows", "linux": "Linux", "darwin": "macOS"}[platform_key()]


# ---------------------------------------------------------------------------
# Directorio compartido de configuración de CCTV Desktop
# ---------------------------------------------------------------------------

def shared_config_dir() -> Path:
    """Directorio compartido por CCTV Setup y CCTV Viewer.

    - Windows: %LOCALAPPDATA%\\CCTVDesktop
    - Linux:   $XDG_CONFIG_HOME/cctv-desktop  (o ~/.config/cctv-desktop)
    - macOS:   ~/Library/Application Support/CCTVDesktop

    La variable de entorno CCTV_DESKTOP_HOME permite aislar pruebas o instalar
    en una ubicación personalizada (la usan ambos ejecutables por igual).
    """
    override = os.environ.get("CCTV_DESKTOP_HOME", "").strip()
    if override:
        base = Path(override).expanduser()
    elif is_windows():
        root = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or str(
            Path.home() / "AppData" / "Local"
        )
        base = Path(root) / "CCTVDesktop"
    elif platform_key() == "darwin":
        base = Path.home() / "Library" / "Application Support" / "CCTVDesktop"
    else:
        root = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
        base = Path(root) / "cctv-desktop"
    base.mkdir(parents=True, exist_ok=True)
    return base


def config_file() -> Path:
    return shared_config_dir() / "config.json"


def secret_key_file() -> Path:
    return shared_config_dir() / "secret.key"


def backup_dir() -> Path:
    d = shared_config_dir() / "backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


def log_dir() -> Path:
    d = shared_config_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def webengine_profile_dir() -> Path:
    d = shared_config_dir() / "webengine"
    d.mkdir(parents=True, exist_ok=True)
    return d


def cache_dir() -> Path:
    d = shared_config_dir() / "cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def app_log_file() -> Path:
    return log_dir() / "cctv-desktop.log"


# ---------------------------------------------------------------------------
# Agent DVR: instalación, puerto, servicio
# ---------------------------------------------------------------------------

@dataclass
class AgentInstall:
    install_dir: Path
    xml_dir: Path
    media_dir: Path
    port: int
    service_name: str
    platform: str
    executable: Optional[Path] = None
    tray_executable: Optional[Path] = None

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def config_json(self) -> Path:
        return self.xml_dir / "config.json"

    @property
    def objects_json(self) -> Path:
        return self.xml_dir / "objects.json"

    @property
    def layouts_json(self) -> Path:
        return self.xml_dir / "layouts.json"

    def exists(self) -> bool:
        return self.xml_dir.is_dir()

    def to_public_dict(self) -> dict:
        """Sin datos sensibles; para mostrar en la interfaz."""
        return {
            "install_dir": str(self.install_dir),
            "xml_dir": str(self.xml_dir),
            "media_dir": str(self.media_dir),
            "port": self.port,
            "service_name": self.service_name,
            "platform": self.platform,
            "executable": str(self.executable) if self.executable else "",
            "tray_executable": str(self.tray_executable) if self.tray_executable else "",
        }


def _valid_port(value) -> Optional[int]:
    try:
        p = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return p if 1 <= p <= 65535 else None


def read_agent_port(xml_dir: Path, default: int = 8090) -> int:
    """Puerto local de Agent DVR.

    Agent escribe el puerto activo en Media/XML/current_port.txt (y port.txt).
    Si no existe, se usa ServerPort de config.json y, por último, 8090.
    """
    for name in ("current_port.txt", "port.txt"):
        f = xml_dir / name
        try:
            if f.is_file():
                p = _valid_port(f.read_text(encoding="utf-8", errors="ignore"))
                if p:
                    return p
        except OSError:
            pass
    try:
        cfg = json.loads((xml_dir / "config.json").read_text(encoding="utf-8-sig"))
        p = _valid_port(cfg.get("ServerPort"))
        if p:
            return p
    except (OSError, ValueError, TypeError):
        pass
    return default


def _linux_systemd_dirs() -> Iterable[Path]:
    """Directorios declarados en unidades systemd de Agent DVR (solo lectura)."""
    for f in (
        Path("/etc/systemd/system/AgentDVR.service"),
        Path("/etc/systemd/system/agentdvr.service"),
        Path("/lib/systemd/system/AgentDVR.service"),
    ):
        try:
            if not f.is_file():
                continue
            text = f.read_text(encoding="utf-8", errors="ignore")
            m = re.search(r"^WorkingDirectory=(.+)$", text, re.M)
            if m:
                p = Path(m.group(1).strip().strip('"'))
                if p.is_dir():
                    yield p
        except OSError:
            pass


def _windows_registry_dirs() -> Iterable[Path]:
    if not is_windows():
        return
    try:
        import winreg  # type: ignore
    except Exception:
        return
    keys = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    for hive, path in keys:
        try:
            root = winreg.OpenKey(hive, path)
        except OSError:
            continue
        with root:
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(root, i)
                except OSError:
                    break
                i += 1
                try:
                    with winreg.OpenKey(root, sub) as k:
                        try:
                            name = str(winreg.QueryValueEx(k, "DisplayName")[0])
                        except OSError:
                            continue
                        low = name.lower()
                        if "agent dvr" not in low and "agentdvr" not in low and not low.startswith("agent "):
                            continue
                        try:
                            loc = str(winreg.QueryValueEx(k, "InstallLocation")[0]).strip().strip('"')
                        except OSError:
                            loc = ""
                        if loc:
                            yield Path(loc)
                except OSError:
                    continue


def candidate_agent_dirs() -> list[Path]:
    env_dir = os.environ.get("CCTV_AGENT_DIR", "").strip()
    out: list[Path] = []
    if env_dir:
        out.append(Path(env_dir).expanduser())

    if is_windows():
        for root in (
            os.environ.get("ProgramFiles"),
            os.environ.get("ProgramFiles(x86)"),
            os.environ.get("ProgramW6432"),
        ):
            if root:
                out.append(Path(root) / "Agent")
                out.append(Path(root) / "AgentDVR")
                out.append(Path(root) / "Agent DVR")
        lad = os.environ.get("LOCALAPPDATA")
        if lad:
            out.append(Path(lad) / "Programs" / "Agent")
            out.append(Path(lad) / "Programs" / "AgentDVR")
        out.extend(_windows_registry_dirs())
    elif platform_key() == "darwin":
        out.append(Path("/Applications/Agent DVR.app"))
        out.append(Path.home() / "Library" / "Application Support" / "AgentDVR")
        out.append(Path("/Applications/AgentDVR"))
    else:
        out.extend(_linux_systemd_dirs())
        out.extend(
            [
                Path("/opt/AgentDVR"),
                Path("/opt/Agent DVR"),
                Path("/opt/agentdvr"),
                Path("/usr/local/AgentDVR"),
                Path.home() / "AgentDVR",
                Path.home() / "agentdvr",
            ]
        )

    # Deduplicar preservando orden
    seen: set[str] = set()
    uniq: list[Path] = []
    for p in out:
        try:
            key = str(p.expanduser().resolve()) if p.exists() else str(p)
        except OSError:
            key = str(p)
        if key not in seen:
            seen.add(key)
            uniq.append(p)
    return uniq


def _service_name_for(install_dir: Path) -> str:
    if is_windows():
        return "Agent"
    # En Linux el instalador oficial crea AgentDVR.service
    return "AgentDVR"


def _make_install(install_dir: Path, xml_dir: Optional[Path] = None) -> AgentInstall:
    install_dir = install_dir.expanduser()
    xml = xml_dir or (install_dir / "Media" / "XML")
    exe_name = "Agent.exe" if is_windows() else "Agent"
    tray_name = "AgentTray.exe" if is_windows() else "AgentTray"
    exe = install_dir / exe_name
    tray = install_dir / tray_name
    port = read_agent_port(xml)
    return AgentInstall(
        install_dir=install_dir,
        xml_dir=xml,
        media_dir=install_dir / "Media",
        port=port,
        service_name=_service_name_for(install_dir),
        platform=platform_key(),
        executable=exe if exe.exists() else None,
        tray_executable=tray if tray.exists() else None,
    )


def detect_agent_install(
    preferred_dir: Optional[str | Path] = None, preferred_port: Optional[int] = None
) -> Optional[AgentInstall]:
    """Localiza la instalación de Agent DVR.

    Criterio: existe Media/XML (con config.json u objects.json) y el ejecutable
    o el propio directorio XML.  No modifica nada.
    """
    candidates: list[Path] = []
    if preferred_dir:
        candidates.append(Path(preferred_dir).expanduser())
    candidates.extend(candidate_agent_dirs())

    for d in candidates:
        if not d.exists():
            continue
        # macOS .app: buscar Resources/Agent o similar
        subdirs = [d]
        if d.suffix.lower() == ".app":
            subdirs = [d / "Contents" / "Resources", d / "Contents" / "MacOS", d]
        for sd in subdirs:
            xml = sd / "Media" / "XML"
            if not xml.is_dir():
                continue
            exe_name = "Agent.exe" if is_windows() else "Agent"
            if (sd / exe_name).exists() or (xml / "config.json").exists() or (
                xml / "objects.json"
            ).exists():
                inst = _make_install(sd, xml)
                if preferred_port and _valid_port(preferred_port):
                    inst.port = int(preferred_port)
                return inst

    # Último recurso: configurar sólo un directorio XML si nos lo dieron
    if preferred_dir:
        p = Path(preferred_dir).expanduser()
        xml = p if p.name.lower() == "xml" else (p / "Media" / "XML")
        if xml.is_dir() and ((xml / "config.json").exists() or (xml / "objects.json").exists()):
            inst_dir = p.parents[1] if xml.name.lower() == "xml" and p.name.lower() == "xml" else p
            inst = _make_install(inst_dir, xml)
            if preferred_port and _valid_port(preferred_port):
                inst.port = int(preferred_port)
            return inst
    return None


# ---------------------------------------------------------------------------
# Almacenamiento / discos
# ---------------------------------------------------------------------------

def _existing_ancestor(path: Path) -> Path:
    p = path
    while not p.exists() and p != p.parent:
        p = p.parent
    return p


def human_bytes(num: float) -> str:
    try:
        num = float(num)
    except (TypeError, ValueError):
        return "—"
    sign = "-" if num < 0 else ""
    num = abs(num)
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if num < 1024.0 or unit == "PB":
            if unit == "B":
                return f"{sign}{int(num)} {unit}"
            return f"{sign}{num:.1f} {unit}"
        num /= 1024.0
    return f"{sign}{num:.1f} PB"


def disk_usage_info(path: str | Path) -> dict:
    """Espacio total/usado/disponible y porcentaje de uso de la unidad."""
    p = Path(path).expanduser()
    target = _existing_ancestor(p)
    try:
        u = shutil.disk_usage(str(target))
        total, used, free = int(u.total), int(u.used), int(u.free)
        pct = round((used / total) * 100, 1) if total else 0.0
        return {"ok": True, "total": total, "used": used, "free": free, "percent": pct}
    except OSError as exc:
        return {"ok": False, "error": str(exc), "total": 0, "used": 0, "free": 0, "percent": 0.0}


def _linux_mountpoint(path: Path) -> str:
    try:
        target = str(_existing_ancestor(path).resolve())
        best = "/"
        best_len = 0
        with open("/proc/mounts", "r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) < 2:
                    continue
                mp = parts[1].replace("\\040", " ")
                if (target == mp or target.startswith(mp.rstrip("/") + "/")) and len(mp) > best_len:
                    best, best_len = mp, len(mp)
        return best
    except OSError:
        return "/"


def drive_label(path: str | Path) -> str:
    """Unidad / punto de montaje legible (p. ej. «C:» o «/home»)."""
    p = Path(path).expanduser()
    if is_windows():
        drive = os.path.splitdrive(str(p))[0] or str(p)[:3]
        label = ""
        try:
            import ctypes  # type: ignore

            buf = ctypes.create_unicode_buffer(261)
            if ctypes.windll.kernel32.GetVolumeInformationW(
                ctypes.c_wchar_p(drive + "\\"), buf, 260, None, None, None, None, 0
            ):
                label = buf.value
        except Exception:
            label = ""
        return f"{drive} {label}".strip() if label else (drive or str(p))
    if platform_key() == "darwin":
        return "/"
    return _linux_mountpoint(p)


def ensure_dir(path: str | Path) -> Path:
    p = Path(path).expanduser()
    p.mkdir(parents=True, exist_ok=True)
    return p
