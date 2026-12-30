"""Control del servicio de Agent DVR.

Linux:  systemd (AgentDVR.service) y, como alternativa, el proceso Agent.
Windows: servicio de Windows («Agent» / «AgentDVR» / «Agent DVR») mediante
         sc.exe, elevación UAC con PowerShell si hace falta y, como último
         recurso, Agent.exe en segundo plano (modo consola documentado).

Cerrar CCTV Viewer NUNCA detiene el servicio: eso sólo lo hacen las acciones
explícitas de CCTV Setup o la recuperación automática del Viewer.
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from .. import paths
from .client import AgentClient

CREATION_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200


@dataclass
class ServiceStatus:
    running: bool
    state: str  # running | stopped | unknown | not_installed
    service_name: str
    method: str  # systemd | windows-service | process | none
    detail: str = ""
    api_reachable: bool = False


def is_elevated() -> bool:
    if paths.is_windows():
        try:
            import ctypes

            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False
    try:
        return os.geteuid() == 0
    except AttributeError:
        return False


class ServiceManager:
    def __init__(self, install: "paths.AgentInstall", client: Optional[AgentClient] = None):
        self.install = install
        self.client = client
        self._service_name: Optional[str] = None
        self._forced_process_mode = False

    # -- utilidades ---------------------------------------------------------
    @staticmethod
    def _run(cmd: list[str], timeout: float = 30.0) -> subprocess.CompletedProcess:
        flags = 0
        if paths.is_windows():
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            return subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                text=True,
                errors="replace",
                timeout=timeout,
                creationflags=flags if paths.is_windows() else 0,
            )
        except FileNotFoundError:
            return subprocess.CompletedProcess(cmd, 127, "", "no encontrado")
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(cmd, 124, "", "tiempo de espera agotado")
        except OSError as exc:
            return subprocess.CompletedProcess(cmd, 126, "", str(exc))

    def _candidate_service_names(self) -> list[str]:
        base = self.install.service_name or ("Agent" if paths.is_windows() else "AgentDVR")
        if paths.is_windows():
            names = [base, "Agent", "AgentDVR", "Agent DVR", "AgentDVRService"]
        else:
            names = [base, "AgentDVR", "agentdvr", "agent", "Agent DVR"]
        out = []
        for n in names:
            if n and n not in out:
                out.append(n)
        return out

    def service_name(self) -> str:
        if self._service_name:
            return self._service_name
        self._service_name = self._detect_service_name() or self._candidate_service_names()[0]
        return self._service_name

    def _detect_service_name(self) -> Optional[str]:
        if paths.is_windows():
            for n in self._candidate_service_names():
                r = self._run(["sc.exe", "query", n], timeout=8)
                if r.returncode == 0:
                    return n
            return None
        # Linux: buscar unidad systemd existente
        for n in self._candidate_service_names():
            unit = n if n.endswith(".service") else n + ".service"
            r = self._run(["systemctl", "show", "-p", "LoadState", "--value", unit], timeout=6)
            if r.returncode == 0 and r.stdout.strip() in ("loaded", "masked", "static", "enabled"):
                return unit[: -len(".service")]
            # “not-found” o error -> siguiente
        return None

    def has_service(self) -> bool:
        return self._detect_service_name() is not None

    # -- estado -------------------------------------------------------------
    def _linux_agent_pids(self) -> list[int]:
        pids: list[int] = []
        proc = Path("/proc")
        if not proc.is_dir():
            return pids
        target = str(self.install.install_dir)
        for entry in proc.iterdir():
            if not entry.name.isdigit():
                continue
            try:
                comm = (entry / "comm").read_text(errors="ignore").strip()
                if comm != "Agent":
                    continue
                try:
                    cwd = os.readlink(entry / "cwd")
                except OSError:
                    cwd = ""
                if not cwd or os.path.realpath(cwd) == os.path.realpath(target):
                    pids.append(int(entry.name))
            except (OSError, ValueError):
                continue
        return pids

    def _windows_agent_pids(self) -> list[int]:
        exe = str(self.install.executable or (self.install.install_dir / "Agent.exe"))
        ps = (
            "Get-Process -Name Agent -ErrorAction SilentlyContinue | "
            f"Where-Object {{ $_.Path -eq '{exe.replace(chr(39), chr(39) * 2)}' }} | "
            "ForEach-Object { $_.Id }"
        )
        r = self._run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], timeout=12)
        pids = []
        for line in r.stdout.splitlines():
            line = line.strip()
            if line.isdigit():
                pids.append(int(line))
        if pids:
            return pids
        # Fallback rápido: tasklist
        r = self._run(["tasklist", "/FI", "IMAGENAME eq Agent.exe", "/NH"], timeout=8)
        if "Agent.exe" in r.stdout:
            for line in r.stdout.splitlines():
                parts = line.split()
                if len(parts) >= 2 and parts[0].lower() == "agent.exe" and parts[1].isdigit():
                    pids.append(int(parts[1]))
        return pids

    def process_running(self) -> bool:
        try:
            if paths.is_windows():
                return bool(self._windows_agent_pids())
            return bool(self._linux_agent_pids())
        except Exception:
            return False

    def status(self) -> ServiceStatus:
        api_ok = bool(self.client and self.client.ping())
        svc = self._detect_service_name()
        if paths.is_windows():
            if svc:
                r = self._run(["sc.exe", "query", svc], timeout=8)
                out = (r.stdout or "") + (r.stderr or "")
                running = "RUNNING" in out.upper()
                if running or api_ok:
                    return ServiceStatus(True, "running", svc, "windows-service", "Servicio de Windows en ejecución", api_ok)
                state = "stopped"
                if "STOP_PENDING" in out.upper():
                    state = "stopped"
                return ServiceStatus(False, state, svc, "windows-service", "Servicio de Windows detenido", api_ok)
            if api_ok or self.process_running():
                return ServiceStatus(True, "running", "", "process", "Agent.exe en ejecución (sin servicio)", api_ok)
            return ServiceStatus(False, "not_installed", "", "none", "No se encontró el servicio de Agent DVR", False)

        # Linux
        if svc:
            r = self._run(["systemctl", "is-active", svc + ".service"], timeout=8)
            val = (r.stdout or "").strip()
            running = val == "active" or api_ok
            if val == "activating" and not api_ok:
                return ServiceStatus(False, "stopped", svc, "systemd", "El servicio está arrancando", api_ok)
            if running:
                return ServiceStatus(True, "running", svc, "systemd", "Servicio systemd activo", api_ok)
            if self.process_running():
                return ServiceStatus(True, "running", svc, "systemd", "Proceso Agent en ejecución", api_ok)
            return ServiceStatus(False, "stopped", svc, "systemd", f"Servicio systemd inactivo ({val or 'inactive'})", api_ok)
        if api_ok or self.process_running():
            return ServiceStatus(True, "running", "", "process", "Proceso Agent en ejecución", api_ok)
        return ServiceStatus(False, "not_installed", "", "none", "No se encontró AgentDVR.service ni el proceso Agent", False)

    # -- ejecución con elevación -------------------------------------------
    def _run_linux_privileged(self, args: list[str], timeout: float = 60.0) -> tuple[bool, str]:
        """Ejecuta systemctl directamente, con sudo -n o con pkexec (diálogo GUI)."""
        unit = args[-1]
        direct = self._run(["systemctl", args[0], unit], timeout=timeout)
        if direct.returncode == 0:
            return True, direct.stderr.strip()
        # sudo sin contraseña
        if shutil.which("sudo") and not is_elevated():
            r = self._run(["sudo", "-n", "systemctl", args[0], unit], timeout=timeout)
            if r.returncode == 0:
                return True, r.stderr.strip()
        # pkexec (pide contraseña en escritorio)
        if not is_elevated() and shutil.which("pkexec") and (
            os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
        ):
            r = self._run(["pkexec", "systemctl", args[0], unit], timeout=120)
            if r.returncode == 0:
                return True, r.stderr.strip()
        msg = (direct.stderr or direct.stdout or "permiso denegado").strip()
        return False, msg

    def _run_windows_elevated(self, args: list[str], timeout: float = 60.0) -> tuple[bool, str]:
        r = self._run(args, timeout=timeout)
        if r.returncode == 0:
            return True, ""
        # UAC: relanzar sc.exe como administrador
        if not is_elevated():
            quoted = ",".join("'" + a.replace("'", "''") + "'" for a in args[1:])
            ps = (
                f"$p = Start-Process -FilePath '{args[0]}' -ArgumentList @({quoted}) "
                "-Verb RunAs -Wait -PassThru -WindowStyle Hidden; exit $p.ExitCode"
            )
            r2 = self._run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], timeout=timeout + 60)
            if r2.returncode == 0:
                return True, ""
            return False, (r2.stderr or r.stderr or "No se pudo obtener permisos de administrador").strip()
        return False, (r.stderr or r.stdout or "error").strip()

    # -- iniciar / detener --------------------------------------------------
    def _launch_agent_process(self) -> bool:
        exe = self.install.executable
        if not exe or not Path(exe).exists():
            return False
        try:
            kwargs: dict = {
                "cwd": str(self.install.install_dir),
                "stdin": subprocess.DEVNULL,
                "stdout": subprocess.DEVNULL,
                "stderr": subprocess.DEVNULL,
                "close_fds": True,
            }
            if paths.is_windows():
                kwargs["creationflags"] = CREATION_NO_WINDOW | DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
            else:
                kwargs["start_new_session"] = True
            subprocess.Popen([str(exe)], **kwargs)
            return True
        except OSError:
            return False

    def start(self) -> tuple[bool, str]:
        if self.client and self.client.ping():
            return True, "Agent DVR ya está en ejecución"
        svc = self._detect_service_name()
        if svc:
            if paths.is_windows():
                ok, err = self._run_windows_elevated(["sc.exe", "start", svc])
            else:
                ok, err = self._run_linux_privileged(["start", svc])
            if ok:
                return True, f"Servicio {svc} iniciado"
            # Si el servicio existe pero no se pudo iniciar, probar proceso directo
            if self._launch_agent_process():
                return True, f"No se pudo iniciar el servicio ({err}); se inició Agent en segundo plano"
            return False, f"No se pudo iniciar el servicio {svc}: {err}"
        if self._launch_agent_process():
            return True, "Agent DVR iniciado en segundo plano"
        return False, "No se encontró el servicio ni el ejecutable de Agent DVR"

    def stop(self) -> tuple[bool, str]:
        svc = self._detect_service_name()
        if svc:
            if paths.is_windows():
                ok, err = self._run_windows_elevated(["sc.exe", "stop", svc])
            else:
                ok, err = self._run_linux_privileged(["stop", svc])
            if ok:
                self.wait_api_down(15)
                return True, f"Servicio {svc} detenido"
            # último recurso: terminar el proceso de esta instalación
            if self._terminate_process():
                return True, f"Servicio no detenido por systemd ({err}); proceso Agent finalizado"
            return False, f"No se pudo detener el servicio {svc}: {err}"
        if self._terminate_process():
            return True, "Proceso Agent finalizado"
        return False, "Agent DVR no está en ejecución"

    def _terminate_process(self) -> bool:
        if paths.is_windows():
            pids = self._windows_agent_pids()
            if not pids:
                return False
            ps = "Stop-Process -Id " + ",".join(str(p) for p in pids) + " -Force -ErrorAction SilentlyContinue"
            r = self._run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], timeout=15)
            if r.returncode == 0:
                self.wait_api_down(10)
                return True
            for pid in pids:
                self._run(["taskkill", "/PID", str(pid), "/F"], timeout=10)
            self.wait_api_down(10)
            return True
        pids = self._linux_agent_pids()
        if not pids:
            return False
        for pid in pids:
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            except PermissionError:
                if shutil.which("sudo"):
                    self._run(["sudo", "-n", "kill", "-TERM", str(pid)], timeout=10)
        self.wait_api_down(12)
        return not self.process_running() or not (self.client and self.client.ping())

    def restart(self) -> tuple[bool, str]:
        ok, msg = self.stop()
        if not ok and "no está en ejecución" not in msg.lower():
            return False, msg
        time.sleep(1.0)
        return self.start()

    # -- esperas ------------------------------------------------------------
    def wait_for_api(self, timeout: float = 45.0, interval: float = 0.7) -> bool:
        if not self.client:
            time.sleep(min(timeout, 2.0))
            return True
        end = time.time() + timeout
        while time.time() < end:
            if self.client.ping(timeout=2.0):
                return True
            time.sleep(interval)
        return False

    def wait_api_down(self, timeout: float = 15.0) -> bool:
        if not self.client:
            time.sleep(1.0)
            return True
        end = time.time() + timeout
        while time.time() < end:
            if not self.client.ping(timeout=1.0):
                return True
            time.sleep(0.5)
        return False

    def ensure_running(self, progress: Optional[Callable[[str], None]] = None, timeout: float = 45.0) -> tuple[bool, str]:
        """Comprueba la API; si no responde intenta iniciar el servicio y espera."""
        def say(msg: str) -> None:
            if progress:
                try:
                    progress(msg)
                except Exception:
                    pass

        if not self.install.exists():
            return False, "Agent DVR no está instalado en este equipo"
        if self.client and self.client.ping(timeout=2.0):
            return True, "Agent DVR está en ejecución"
        st = self.status()
        if st.method == "none":
            say("No se encontró el servicio de Agent DVR; iniciando Agent directamente…")
        else:
            say(f"Iniciando Agent DVR ({st.service_name or 'servicio'})…")
        ok, msg = self.start()
        if not ok:
            return False, msg
        say("Esperando a que Agent DVR esté disponible…")
        if self.wait_for_api(timeout=timeout):
            return True, "Agent DVR iniciado correctamente"
        return False, "Agent DVR no respondió a tiempo. Comprueba el puerto y los registros de Agent DVR."
