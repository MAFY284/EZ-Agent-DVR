"""Utilidades RTSP / ONVIF para construir URLs y probar conexiones.

La prueba RTSP es una implementación mínima del protocolo (OPTIONS/DESCRIBE con
autenticación Basic o Digest) pensada para validar credenciales y alcanzabilidad
antes de guardar la cámara en Agent DVR.  No se usa para reproducir vídeo.
"""
from __future__ import annotations

import hashlib
import os
import re
import socket
import uuid
from dataclasses import dataclass
from typing import Optional
from urllib.parse import quote, urlsplit

import requests


@dataclass
class RtspParts:
    scheme: str
    username: str
    password: str
    host: str
    port: int
    path: str

    def url(self, with_credentials: bool = True) -> str:
        auth = ""
        if with_credentials and self.username:
            auth = quote(self.username, safe="")
            if self.password:
                auth += ":" + quote(self.password, safe="")
            auth += "@"
        host = f"[{self.host}]" if ":" in self.host and not self.host.startswith("[") else self.host
        return f"{self.scheme}://{auth}{host}:{self.port}{self.path}"


def parse_rtsp_url(url: str) -> RtspParts:
    raw = (url or "").strip()
    if not raw:
        raise ValueError("La URL RTSP está vacía")
    if "://" not in raw:
        raw = "rtsp://" + raw
    sp = urlsplit(raw)
    scheme = (sp.scheme or "rtsp").lower()
    if scheme not in ("rtsp", "rtsps"):
        raise ValueError("La URL debe comenzar por rtsp:// o rtsps://")
    if not sp.hostname:
        raise ValueError("La URL no indica un servidor válido")
    try:
        port = sp.port or (322 if scheme == "rtsps" else 554)
    except ValueError as exc:
        raise ValueError("Puerto RTSP no válido") from exc
    path = sp.path or "/"
    if sp.query:
        path += "?" + sp.query
    return RtspParts(
        scheme=scheme,
        username=sp.username or "",
        password=sp.password or "",
        host=sp.hostname,
        port=port,
        path=path,
    )


def build_rtsp_url(
    host: str,
    port: int = 554,
    path: str = "/stream1",
    username: str = "",
    password: str = "",
    scheme: str = "rtsp",
) -> str:
    host = (host or "").strip()
    if not host:
        raise ValueError("Indica la dirección IP o nombre del servidor")
    host = re.sub(r"^(rtsp|rtsps|https?)://", "", host, flags=re.I).strip("/")
    if ":" in host and not host.startswith("["):
        host_part, _, maybe_port = host.rpartition(":")
        if maybe_port.isdigit() and host_part:
            host = host_part
            if port in (0, 554):
                port = int(maybe_port)
    p = (path or "").strip()
    if not p:
        p = "/"
    if not p.startswith("/"):
        p = "/" + p
    return RtspParts(
        scheme=scheme,
        username=username or "",
        password=password or "",
        host=host,
        port=int(port or 554),
        path=p,
    ).url()


def redact_url(url: str) -> str:
    """URL sin contraseña, apta para mostrar en la interfaz o en registros."""
    try:
        p = parse_rtsp_url(url)
        return p.url(with_credentials=False)
    except ValueError:
        return re.sub(r"(://[^:/@\s]+):[^@/\s]+@", r"\1:***@", url or "")


def _md5(s: str) -> str:
    return hashlib.md5(s.encode("utf-8")).hexdigest()


def _read_rtsp_response(sock: socket.socket, timeout: float) -> tuple[int, str, dict, str]:
    sock.settimeout(timeout)
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(4096)
        if not chunk:
            break
        data += chunk
        if len(data) > 65536:
            break
    head, _, rest = data.partition(b"\r\n\r\n")
    lines = head.decode("iso-8859-1", errors="ignore").split("\r\n")
    status = 0
    if lines and lines[0].upper().startswith("RTSP/"):
        parts = lines[0].split()
        if len(parts) >= 2 and parts[1].isdigit():
            status = int(parts[1])
    headers: dict[str, str] = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    length = 0
    try:
        length = int(headers.get("content-length", "0") or 0)
    except ValueError:
        length = 0
    body = rest
    if length > 0:
        sock.settimeout(timeout)
        while len(body) < length:
            chunk = sock.recv(4096)
            if not chunk:
                break
            body += chunk
        body = body[:length]
    return status, lines[0] if lines else "", headers, body.decode("utf-8", errors="replace")


def _digest_authorization(challenge: str, username: str, password: str, method: str, uri: str) -> Optional[str]:
    if not challenge.lower().startswith("digest "):
        return None
    params = dict(re.findall(r'(\w+)=(?:"([^"]*)"|([^,\s]+))', challenge))
    flat = {k: (a or b) for k, (a, b) in params.items()}
    realm = flat.get("realm", "")
    nonce = flat.get("nonce", "")
    opaque = flat.get("opaque", "")
    qop_raw = flat.get("qop", "")
    algorithm = flat.get("algorithm", "MD5").upper()
    if algorithm not in ("MD5", "MD5-SESS"):
        return None
    cnonce = uuid.uuid4().hex[:16]
    nc = "00000001"
    ha1 = _md5(f"{username}:{realm}:{password}")
    if algorithm == "MD5-SESS":
        ha1 = _md5(f"{ha1}:{nonce}:{cnonce}")
    ha2 = _md5(f"{method}:{uri}")
    qops = [q.strip() for q in qop_raw.split(",") if q.strip()]
    if "auth" in qops or qop_raw:
        qop = "auth" if "auth" in qops else qops[0]
        response = _md5(f"{ha1}:{nonce}:{nc}:{cnonce}:{qop}:{ha2}")
        extra = f', qop={qop}, nc={nc}, cnonce="{cnonce}"'
    else:
        response = _md5(f"{ha1}:{nonce}:{ha2}")
        extra = ""
    auth = (
        f'Digest username="{username}", realm="{realm}", nonce="{nonce}", '
        f'uri="{uri}", response="{response}", algorithm={algorithm}{extra}'
    )
    if opaque:
        auth += f', opaque="{opaque}"'
    return auth


def _rtsp_exchange(host: str, port: int, request: str, timeout: float) -> tuple[int, str, dict, str]:
    with socket.create_connection((host, port), timeout=timeout) as sock:
        sock.sendall(request.encode("utf-8"))
        return _read_rtsp_response(sock, timeout)


def rtsp_probe(url: str, username: str = "", password: str = "", timeout: float = 5.0) -> tuple[bool, str]:
    """Prueba una URL RTSP.  Devuelve (ok, mensaje en español)."""
    try:
        parts = parse_rtsp_url(url)
    except ValueError as exc:
        return False, str(exc)
    user = username if username != "" else parts.username
    pwd = password if password != "" else parts.password
    uri = parts.url(with_credentials=False)
    host = parts.host
    port = parts.port
    try:
        socket.create_connection((host, port), timeout=timeout).close()
    except OSError as exc:
        return False, f"No se puede conectar con {host}:{port} ({exc.strerror or exc})"

    headers = [
        f"DESCRIBE {uri} RTSP/1.0",
        "CSeq: 1",
        "User-Agent: CCTVDesktop/1.0",
        "Accept: application/sdp",
    ]
    if user:
        import base64

        token = base64.b64encode(f"{user}:{pwd}".encode("utf-8")).decode("ascii")
        headers.append(f"Authorization: Basic {token}")
    req = "\r\n".join(headers) + "\r\n\r\n"
    try:
        status, status_line, resp_headers, body = _rtsp_exchange(host, port, req, timeout)
        if status == 401:
            challenge = resp_headers.get("www-authenticate", "")
            if not user:
                return False, "El servidor requiere usuario y contraseña (RTSP 401)"
            auth = None
            if challenge.lower().startswith("digest "):
                auth = _digest_authorization(challenge, user, pwd, "DESCRIBE", uri)
                cseq = "2"
            else:
                import base64

                token = base64.b64encode(f"{user}:{pwd}".encode("utf-8")).decode("ascii")
                auth = f"Basic {token}"
                cseq = "2"
            if not auth:
                return False, "Método de autenticación RTSP no soportado por la prueba"
            req2 = (
                f"DESCRIBE {uri} RTSP/1.0\r\nCSeq: {cseq}\r\nUser-Agent: CCTVDesktop/1.0\r\n"
                f"Accept: application/sdp\r\nAuthorization: {auth}\r\n\r\n"
            )
            status, status_line, resp_headers, body = _rtsp_exchange(host, port, req2, timeout)
        if status == 200:
            server = resp_headers.get("server", "")
            tracks = len(re.findall(r"^m=", body, flags=re.M))
            info = "Conexión RTSP correcta"
            if tracks:
                info += f" ({tracks} pista{'s' if tracks != 1 else ''} de vídeo/audio)"
            if server:
                info += f" · {server}"
            return True, info
        if status in (401, 403):
            return False, f"Credenciales rechazadas por la cámara (RTSP {status})"
        if status == 404:
            return False, "La ruta RTSP no existe en la cámara (RTSP 404)"
        return False, f"La cámara respondió RTSP {status or 'sin respuesta'}"
    except socket.timeout:
        return False, "Tiempo de espera agotado al conectar por RTSP"
    except OSError as exc:
        return False, f"Error de red RTSP: {exc}"


def tcp_probe(host: str, port: int, timeout: float = 4.0) -> tuple[bool, str]:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True, f"Puerto {port} accesible"
    except OSError as exc:
        return False, f"No se puede conectar con {host}:{port} ({exc.strerror or exc})"


def onvif_probe(endpoint: str, username: str = "", password: str = "", timeout: float = 5.0) -> tuple[bool, str]:
    url = (endpoint or "").strip()
    if not url:
        return False, "Indica la URL ONVIF (http://IP:puerto/onvif/device_service)"
    if "://" not in url:
        url = "http://" + url
    try:
        r = requests.get(
            url, timeout=timeout, auth=(username, password) if username else None, verify=False
        )
        if r.status_code == 401:
            return False, "El dispositivo ONVIF responde pero rechaza las credenciales (HTTP 401)"
        if r.status_code < 500:
            return True, f"Dispositivo ONVIF accesible (HTTP {r.status_code})"
        return False, f"El dispositivo ONVIF respondió con error HTTP {r.status_code}"
    except requests.exceptions.RequestException as exc:
        return False, f"No se puede conectar con el dispositivo ONVIF: {exc.__class__.__name__}"


def discover_onvif(timeout: float = 3.0) -> list[dict]:
    """Descubrimiento WS-Discovery básico (multicast UDP 239.255.255.250:3702)."""
    message = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" '
        'xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
        'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" '
        'xmlns:dn="http://www.onvif.org/ver10/network/wsdl">'
        "<e:Header><w:MessageID>uuid:" + str(uuid.uuid4()) + "</w:MessageID>"
        "<w:To e:mustUnderstand=\"true\">urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>"
        "<w:Action e:mustUnderstand=\"true\">http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action>"
        "</e:Header><e:Body><d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe></e:Body>"
        "</e:Envelope>"
    ).encode("utf-8")
    results: dict[str, dict] = {}
    try:
        import xml.etree.ElementTree as ET

        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        sock.settimeout(timeout)
        sock.sendto(message, ("239.255.255.250", 3702))
        import time

        end = time.time() + timeout
        while time.time() < end:
            try:
                data, addr = sock.recvfrom(65535)
            except socket.timeout:
                break
            text = data.decode("utf-8", errors="ignore")
            addrs = re.search(r"<[^>]*XAddrs[^>]*>([^<]+)<", text)
            if not addrs:
                continue
            for url in addrs.group(1).split():
                if url.startswith("http"):
                    results.setdefault(url, {"xaddr": url, "host": addr[0], "scopes": ""})
            scopes = re.search(r"<[^>]*Scopes[^>]*>([^<]+)<", text)
            if scopes:
                for r in results.values():
                    if r["host"] == addr[0] and not r["scopes"]:
                        r["scopes"] = scopes.group(1)[:200]
        sock.close()
    except OSError:
        pass
    return list(results.values())
