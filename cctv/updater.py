"""Actualizaciones desde GitHub (releases de MAFY284/EZ-Agent-DVR).

- En ejecutables empaquetados (PyInstaller): consulta la última release, descarga
  el ZIP de la plataforma y lanza un script que espera a que la aplicación se
  cierre, sustituye los archivos y vuelve a abrir CCTV Setup.
- En ejecución desde código fuente: hace `git fetch` + `git pull --ff-only` en
  el repositorio local.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import requests

from . import paths
from .version import APP_VERSION

GITHUB_REPO = "MAFY284/EZ-Agent-DVR"
GITHUB_URL = f"https://github.com/{GITHUB_REPO}"
API_LATEST = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
API_TAGS = f"https://api.github.com/repos/{GITHUB_REPO}/tags"


@dataclass
class UpdateInfo:
    available: bool = False
    current: str = APP_VERSION
    latest: str = ""
    tag: str = ""
    notes: str = ""
    html_url: str = ""
    asset_url: str = ""
    asset_name: str = ""
    published_at: str = ""
    error: str = ""
    platform: str = ""


def parse_version(text: str) -> tuple[int, ...]:
    """Convierte «v1.2.3» / «1.2.3-beta» en (1, 2, 3)."""
    raw = str(text or "").strip().lstrip("vV")
    m = re.match(r"(\d+(?:\.\d+)*)", raw)
    if not m:
        return (0,)
    parts = [int(p) for p in m.group(1).split(".")]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def is_newer(remote: str, local: str) -> bool:
    return parse_version(remote) > parse_version(local)


def _pick_asset(assets: list[dict], platform: str) -> Optional[dict]:
    zips = []
    for a in assets:
        name = str(a.get("name") or "")
        low = name.lower()
        if not low.endswith(".zip"):
            continue
        if platform == "windows" and "windows" in low:
            zips.append(a)
        elif platform == "linux" and "linux" in low:
            zips.append(a)
        elif platform not in ("windows", "linux") and platform in low:
            zips.append(a)
    return zips[0] if zips else None


def check_for_update(
    current: str = APP_VERSION,
    platform: Optional[str] = None,
    repo: str = GITHUB_REPO,
    timeout: float = 10.0,
) -> UpdateInfo:
    platform = platform or paths.platform_key()
    info = UpdateInfo(current=current, platform=platform)
    url = f"https://api.github.com/repos/{repo}/releases/latest" if repo != GITHUB_REPO else API_LATEST
    headers = {"Accept": "application/vnd.github+json", "User-Agent": f"CCTVDesktop/{APP_VERSION}"}
    try:
        r = requests.get(url, headers=headers, timeout=timeout)
        if r.status_code == 404:
            info.error = "Todavía no hay ninguna versión publicada en GitHub."
            return info
        if r.status_code == 403 and "rate limit" in (r.text or "").lower():
            info.error = "GitHub ha limitado las consultas temporalmente. Inténtalo más tarde."
            return info
        r.raise_for_status()
        data = r.json()
    except requests.exceptions.RequestException as exc:
        info.error = f"No se pudo consultar GitHub: {exc.__class__.__name__}"
        return info
    except ValueError:
        info.error = "GitHub devolvió una respuesta no válida."
        return info

    tag = str(data.get("tag_name") or "")
    info.tag = tag
    info.latest = tag.lstrip("vV") or APP_VERSION
    info.notes = str(data.get("body") or "")
    info.html_url = str(data.get("html_url") or GITHUB_URL)
    info.published_at = str(data.get("published_at") or "")
    asset = _pick_asset(data.get("assets") or [], platform)
    if asset:
        info.asset_url = str(asset.get("browser_download_url") or "")
        info.asset_name = str(asset.get("name") or "")
    info.available = is_newer(tag, current)
    if info.available and not info.asset_url:
        info.error = (
            f"La versión v{info.latest} existe, pero la release no incluye un ZIP para {platform}. "
            "Puedes descargarla manualmente desde GitHub."
        )
    return info


def check_git_remote_version(repo_dir: Path, branch: str = "main") -> tuple[Optional[str], str]:
    """Obtiene la versión de la rama remota (sin modificar el repositorio)."""
    try:
        r = subprocess.run(
            ["git", "-C", str(repo_dir), "fetch", "--quiet", "origin", branch],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if r.returncode != 0:
            return None, (r.stderr or r.stdout or "git fetch falló").strip()
        r = subprocess.run(
            ["git", "-C", str(repo_dir), "show", f"origin/{branch}:cctv/version.py"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if r.returncode == 0:
            m = re.search(r'APP_VERSION\s*=\s*["\']([^"\']+)["\']', r.stdout)
            if m:
                return m.group(1), ""
        r = subprocess.run(
            ["git", "-C", str(repo_dir), "rev-parse", f"origin/{branch}"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        return None, (r.stderr or "").strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, str(exc)


def project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def download_update(info: UpdateInfo, dest_dir: Optional[Path] = None, progress: Optional[Callable[[int, int], None]] = None) -> Path:
    if not info.asset_url:
        raise RuntimeError("La release no tiene un archivo ZIP descargable para esta plataforma.")
    dest = Path(dest_dir or tempfile.mkdtemp(prefix="cctv-update-"))
    dest.mkdir(parents=True, exist_ok=True)
    filename = info.asset_name or f"EZ-Agent-DVR-{info.latest}-{info.platform}.zip"
    target = dest / filename
    headers = {"User-Agent": f"CCTVDesktop/{APP_VERSION}"}
    with requests.get(info.asset_url, headers=headers, stream=True, timeout=60) as r:
        r.raise_for_status()
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        with open(target, "wb") as fh:
            for chunk in r.iter_content(chunk_size=65536):
                if chunk:
                    fh.write(chunk)
                    done += len(chunk)
                    if progress:
                        try:
                            progress(done, total)
                        except Exception:
                            pass
    if not zipfile.is_zipfile(target):
        try:
            target.unlink()
        except OSError:
            pass
        raise RuntimeError("El archivo descargado no es un ZIP válido.")
    return target


def _looks_like_release_root(path: Path) -> bool:
    return (path / "CCTV-Setup").is_dir() or (path / "CCTV-Viewer").is_dir() or (path / "CCTV-Setup.exe").exists()


def inspect_update_zip(zip_path: Path) -> str:
    """Devuelve la carpeta interna (dentro del ZIP) que contiene las apps."""
    with zipfile.ZipFile(zip_path) as zf:
        # Compress-Archive de Windows puede usar '\' como separador en el ZIP
        names = [n.replace("\\", "/") for n in zf.namelist()]
    roots = {n.split("/")[0] for n in names if n and not n.startswith("__MACOSX")}
    # Si todo está bajo una única carpeta raíz, se elimina ese nivel al extraer
    if len(roots) == 1:
        root = next(iter(roots))
        # ZIP de release: <raiz>/CCTV-Setup/... y <raiz>/CCTV-Viewer/...
        if any(n.startswith(root + "/CCTV-Setup/") or n.startswith(root + "/CCTV-Viewer/") for n in names):
            return root
    return ""


def _frozen_install_root() -> Path:
    base = Path(sys.executable).resolve().parent
    # Layout de release: <raiz>/CCTV-Setup/CCTV-Setup(.exe) y <raiz>/CCTV-Viewer/CCTV-Viewer(.exe)
    if base.name in ("CCTV-Setup", "CCTV-Viewer"):
        return base.parent
    return base


def schedule_update_from_zip(zip_path: Path, relaunch_exe: Optional[Path] = None) -> None:
    """Lanza un script desacoplado que aplicará el ZIP cuando este proceso termine."""
    if not getattr(sys, "frozen", False):
        raise RuntimeError("La actualización por ZIP sólo se usa con los ejecutables empaquetados.")
    root = _frozen_install_root()
    relaunch = Path(relaunch_exe or sys.executable).resolve()
    pid = os.getpid()
    inner = inspect_update_zip(zip_path)
    work = Path(tempfile.mkdtemp(prefix="cctv-updater-"))

    if paths.is_windows():
        script = work / "apply_update.ps1"
        ps = f"""
$ErrorActionPreference = 'Stop'
$pidToWait = {pid}
try {{ Wait-Process -Id $pidToWait -Timeout 60 -ErrorAction SilentlyContinue }} catch {{}}
Start-Sleep -Milliseconds 700
$zip = '{str(zip_path).replace("'", "''")}'
$stage = '{str((work / "stage")).replace("'", "''")}'
$root = '{str(root).replace("'", "''")}'
$inner = '{inner.replace("'", "''")}'
$relaunch = '{str(relaunch).replace("'", "''")}'
if (Test-Path -LiteralPath $stage) {{ Remove-Item -LiteralPath $stage -Recurse -Force }}
Expand-Archive -LiteralPath $zip -DestinationPath $stage -Force
$src = $stage
if ($inner -ne '') {{ $src = Join-Path $stage $inner }}
# Copiar el contenido de cada carpeta dentro de la carpeta equivalente de la instalación
Get-ChildItem -LiteralPath $src -Force | ForEach-Object {{
    $dest = Join-Path $root $_.Name
    if ($_.PSIsContainer) {{
        if (-not (Test-Path -LiteralPath $dest)) {{ New-Item -ItemType Directory -Path $dest -Force | Out-Null }}
        Copy-Item -Path (Join-Path $_.FullName '*') -Destination $dest -Recurse -Force
    }} else {{
        Copy-Item -LiteralPath $_.FullName -Destination $dest -Force
    }}
}}
Start-Process -FilePath $relaunch -WorkingDirectory (Split-Path -Parent $relaunch)
"""
        script.write_text(ps, encoding="utf-8-sig")
        # ¿Tenemos permiso de escritura en la carpeta de instalación?
        writable = os.access(root, os.W_OK)
        if writable:
            cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", str(script)]
            subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                | getattr(subprocess, "DETACHED_PROCESS", 0),
            )
        else:
            # Se necesita UAC: relanzar el script elevado con una lista de argumentos segura
            ps_args = ["-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", str(script)]
            arg_list = ",".join("'" + a.replace("'", "''") + "'" for a in ps_args)
            ps_cmd = (
                "Start-Process -FilePath 'powershell.exe' -Verb RunAs "
                f"-ArgumentList @({arg_list}) -WindowStyle Hidden"
            )
            subprocess.Popen(
                ["powershell", "-NoProfile", "-Command", ps_cmd],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        return

    # Linux / macOS
    script = work / "apply_update.sh"
    def shq(s: str) -> str:
        return "'" + s.replace("'", "'\\''") + "'"

    sh = f"""#!/bin/sh
PID={pid}
while kill -0 "$PID" 2>/dev/null; do sleep 0.5; done
sleep 0.5
ZIP={shq(str(zip_path))}
STAGE={shq(str(work / "stage"))}
ROOT={shq(str(root))}
INNER={shq(inner)}
RELAUNCH={shq(str(relaunch))}
mkdir -p "$STAGE"
if command -v unzip >/dev/null 2>&1; then unzip -q -o "$ZIP" -d "$STAGE"; else python3 -c "import zipfile,sys; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])" "$ZIP" "$STAGE"; fi
SRC="$STAGE"
if [ -n "$INNER" ]; then SRC="$STAGE/$INNER"; fi
copy_files() {{
  for item in "$SRC"/*; do
    [ -e "$item" ] || continue
    cp -a "$item" "$ROOT/" 2>/dev/null || return 1
  done
  return 0
}}
if ! copy_files; then
  if [ "$(id -u)" = "0" ]; then
    cp -a "$SRC"/. "$ROOT"/
  elif command -v sudo >/dev/null 2>&1 && sudo -n true 2>/dev/null; then
    sudo cp -a "$SRC"/. "$ROOT"/
  elif command -v pkexec >/dev/null 2>&1; then
    pkexec sh -c "cp -a '$SRC'/. '$ROOT'/"
  fi
fi
rm -rf "$STAGE"
# Volver a lanzar la aplicación actualizada
if [ -x "$RELAUNCH" ]; then
  "$RELAUNCH" >/dev/null 2>&1 &
fi
"""
    script.write_text(sh, encoding="utf-8")
    os.chmod(script, 0o700)
    subprocess.Popen(
        ["/bin/sh", str(script)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        start_new_session=True,
    )


def update_from_git(repo_dir: Optional[Path] = None, branch: str = "main") -> tuple[bool, str]:
    """Actualiza el código fuente con git pull --ff-only."""
    repo = Path(repo_dir or project_root())
    if not (repo / ".git").exists():
        return False, f"{repo} no es un repositorio git; descarga la última release desde {GITHUB_URL}/releases."
    if not shutil.which("git"):
        return False, "git no está instalado en este equipo."
    try:
        r = subprocess.run(["git", "-C", str(repo), "fetch", "--tags", "origin"], capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            return False, "git fetch falló: " + (r.stderr or r.stdout).strip()
        r = subprocess.run(["git", "-C", str(repo), "pull", "--ff-only", "origin", branch], capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            return False, "git pull falló: " + (r.stderr or r.stdout).strip()
        return True, "Código actualizado desde GitHub. Reinicia CCTV Setup / CCTV Viewer para usar la nueva versión."
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"No se pudo actualizar con git: {exc}"
