"""Protección de credenciales en reposo.

- Windows: DPAPI del usuario (CryptProtectData / CryptUnprotectData).  Las
  credenciales sólo pueden descifrarse en la misma cuenta de usuario y equipo.
- Linux / macOS: Fernet (AES-128-CBC + HMAC) con una clave aleatoria guardada
  en el directorio privado de la aplicación con permisos 0600.

Nunca se escriben contraseñas en claro en config.json ni en los registros.
"""
from __future__ import annotations

import base64
import os
import sys
from pathlib import Path
from typing import Optional

from . import paths

_PREFIX_DPAPI = "dpapi:"
_PREFIX_FERNET = "fernet:"


# ---------------------------------------------------------------------------
# Windows DPAPI
# ---------------------------------------------------------------------------

def _dpapi_available() -> bool:
    return sys.platform.startswith("win")


def _dpapi_protect(data: bytes) -> bytes:
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def _blob(b: bytes):
        buf = ctypes.create_string_buffer(b, len(b))
        return DATA_BLOB(len(b), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    inp, _keep_in = _blob(data)
    out = DATA_BLOB()
    ok = ctypes.windll.crypt32.CryptProtectData(
        ctypes.byref(inp), "CCTVDesktop", None, None, None, 0, ctypes.byref(out)
    )
    if not ok:
        raise OSError("CryptProtectData failed")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def _dpapi_unprotect(data: bytes) -> bytes:
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def _blob(b: bytes):
        buf = ctypes.create_string_buffer(b, len(b))
        return DATA_BLOB(len(b), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    inp, _keep_in = _blob(data)
    out = DATA_BLOB()
    ok = ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(inp), None, None, None, None, 0, ctypes.byref(out)
    )
    if not ok:
        raise OSError("CryptUnprotectData failed")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


# ---------------------------------------------------------------------------
# Fernet (Linux / macOS)
# ---------------------------------------------------------------------------

def _fernet():
    from cryptography.fernet import Fernet  # import local para no exigirlo en Windows

    key_file: Path = paths.secret_key_file()
    if key_file.is_file():
        key = key_file.read_bytes().strip()
    else:
        key = Fernet.generate_key()
        key_file.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(key_file), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(key)
        try:
            os.chmod(key_file, 0o600)
        except OSError:
            pass
    return Fernet(key)


# ---------------------------------------------------------------------------
# API pública
# ---------------------------------------------------------------------------

def protect(secret: Optional[str]) -> str:
    """Cifra un secreto.  Cadena vacía/None -> cadena vacía."""
    if not secret:
        return ""
    raw = secret.encode("utf-8")
    if _dpapi_available():
        try:
            return _PREFIX_DPAPI + base64.b64encode(_dpapi_protect(raw)).decode("ascii")
        except Exception:
            pass  # cae a Fernet si DPAPI falla
    try:
        token = _fernet().encrypt(raw)
        return _PREFIX_FERNET + token.decode("ascii")
    except Exception:
        # Último recurso: no guardar en claro; se devuelve vacío para no filtrar.
        return ""


def unprotect(token: Optional[str]) -> str:
    """Descifra un secreto.  Si el token no es válido devuelve cadena vacía."""
    if not token:
        return ""
    try:
        if token.startswith(_PREFIX_DPAPI):
            return _dpapi_unprotect(base64.b64decode(token[len(_PREFIX_DPAPI):])).decode("utf-8")
        if token.startswith(_PREFIX_FERNET):
            return _fernet().decrypt(token[len(_PREFIX_FERNET):].encode("ascii")).decode("utf-8")
    except Exception:
        return ""
    return ""


def is_protected(token: Optional[str]) -> bool:
    return bool(token) and (token.startswith(_PREFIX_DPAPI) or token.startswith(_PREFIX_FERNET))
