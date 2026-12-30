"""Inicio automático de CCTV Viewer al iniciar sesión (opcional)."""
from __future__ import annotations

import os
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Optional

from . import paths

_LINUX_DESKTOP = "cctv-viewer.desktop"
_LINUX_FILE = "~/.config/autostart/cctv-viewer.desktop"
_WIN_LNK = "CCTV Viewer.lnk"


def _viewer_command() -> tuple[list[str], Optional[str]]:
    """Devuelve (comando, directorio de trabajo) para lanzar CCTV Viewer."""
    if getattr(sys, "frozen", False):
        return [sys.executable], str(Path(sys.executable).parent)
    # Ejecución desde código fuente: usar el módulo con el Python actual
    root = Path(__file__).resolve().parent.parent
    return [sys.executable, "-m", "cctv.viewer_app.main"], str(root)


def _linux_autostart_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "autostart" / _LINUX_DESKTOP


def _windows_startup_dir() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def is_autostart_enabled() -> bool:
    if paths.is_windows():
        d = _windows_startup_dir()
        return (d / _WIN_LNK).exists() or (d / "CCTV Viewer.cmd").exists()
    if paths.platform_key() == "darwin":
        return False
    return _linux_autostart_path().exists()


def set_autostart(enabled: bool) -> tuple[bool, str]:
    """Activa o desactiva el inicio automático. Devuelve (ok, mensaje)."""
    cmd, cwd = _viewer_command()
    if paths.is_windows():
        startup = _windows_startup_dir()
        lnk = startup / _WIN_LNK
        cmd_file = startup / "CCTV Viewer.cmd"
        try:
            if enabled:
                startup.mkdir(parents=True, exist_ok=True)
                if lnk.exists():
                    lnk.unlink()
                if cmd_file.exists():
                    cmd_file.unlink()
                target = cmd[0]
                # Crear acceso directo .lnk con PowerShell (sin dependencias externas)
                ps = (
                    "$ws = New-Object -ComObject WScript.Shell; "
                    f"$s = $ws.CreateShortcut('{str(lnk).replace(chr(39), chr(39) * 2)}'); "
                    f"$s.TargetPath = '{target.replace(chr(39), chr(39) * 2)}'; "
                )
                if cwd:
                    ps += f"$s.WorkingDirectory = '{cwd.replace(chr(39), chr(39) * 2)}'; "
                if len(cmd) > 1:
                    ps += "$s.Arguments = '" + " ".join(cmd[1:]).replace("'", "''") + "'; "
                ps += "$s.WindowStyle = 7; $s.Save()"
                r = subprocess.run(
                    ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                    capture_output=True,
                    text=True,
                    timeout=20,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if r.returncode != 0 or not lnk.exists():
                    # Alternativa: archivo .cmd en la carpeta Inicio
                    line = f'start "" "{target}"'
                    if len(cmd) > 1:
                        line += " " + " ".join(f'"{a}"' for a in cmd[1:])
                    cmd_file.write_text("@echo off\r\n" + line + "\r\n", encoding="utf-8")
                    return True, "Inicio automático activado (archivo .cmd en la carpeta Inicio)."
                return True, "Inicio automático activado (acceso directo en la carpeta Inicio)."
            for f in (lnk, cmd_file):
                if f.exists():
                    f.unlink()
            return True, "Inicio automático desactivado."
        except OSError as exc:
            return False, f"No se pudo modificar el inicio automático: {exc}"

    if paths.platform_key() == "darwin":
        return False, "El inicio automático no está implementado en macOS."

    f = _linux_autostart_path()
    try:
        if enabled:
            f.parent.mkdir(parents=True, exist_ok=True)
            exec_line = " ".join(shlex.quote(a) for a in cmd)
            content = (
                "[Desktop Entry]\n"
                "Type=Application\n"
                "Name=CCTV Viewer\n"
                "Comment=Abre CCTV Viewer al iniciar sesión\n"
                f"Exec={exec_line}\n"
                f"Path={cwd or ''}\n"
                "Terminal=false\n"
                "X-GNOME-Autostart-enabled=true\n"
            )
            f.write_text(content, encoding="utf-8")
            return True, "Inicio automático activado."
        if f.exists():
            f.unlink()
        return True, "Inicio automático desactivado."
    except OSError as exc:
        return False, f"No se pudo modificar el inicio automático: {exc}"
