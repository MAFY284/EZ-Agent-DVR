# API de Agent DVR y configuración

## Endpoints oficiales usados

Base: `http://127.0.0.1:<puerto>` (puerto detectado; 8090 por defecto).

### Consultas

| Método HTTP | Endpoint | Uso en CCTV Desktop |
| --- | --- | --- |
| GET | `/command/ping` | Comprobar si la API está viva |
| GET | `/command/getStatus` | Versión, armado, número de dispositivos |
| GET | `/command/getCapabilities` | Capacidades (informativo) |
| GET | `/command/getSystemStats` | CPU, RAM, disco |
| GET | `/q/loadobjects` | Cámaras, micrófonos, vistas, directorios, ajustes |
| GET | `/q/getobjectstatus?ot=2&oid=N` | Estado en vivo, `recordMode`, `recording` |
| GET | `/q/editobject?ot=2&oid=N` | Formulario JSON de edición (sólo lectura de valores) |
| GET | `/q/editstorage?ident=0` | Formulario JSON de almacenamiento (sólo lectura) |
| POST | `/q/files-window` | Total, tamaño y lista de grabaciones |

### Acciones

| Método HTTP | Endpoint | Uso |
| --- | --- | --- |
| GET | `/command/addCamera` | Alta de cámara IP; con `ot=2&oid=N` edita una existente (nombre, flujos, usuario, contraseña, notas, etc.) |
| GET | `/command/addOnvif` | Alta de cámara ONVIF (perfiles opcionales `substream`/`mainstream`) |
| GET | `/command/setUri` | Cambiar URL de directo/grabación |
| GET | `/command/setname` | Renombrar |
| GET | `/command/switchOn` / `switchOff` | Activar / desactivar dispositivo |
| POST | `/q/deleteobject?ot=2&oid=N` | Eliminar dispositivo (endpoint JSON de la web oficial) |
| GET | `/command/recordConstant` | Grabación continua 24/7 |
| GET | `/command/recordOnDetectOn` | Grabación por movimiento (y activa detector) |
| GET | `/command/recordOnAlertOn` | Grabación por alerta |
| GET | `/command/recordingOff` | Modo manual (sin grabación automática) |
| GET | `/command/runStorageMgmt` | Ejecutar gestión de almacenamiento ahora |
| GET | `/command/arm` / `disarm` | Armar / desarmar (no usado automáticamente salvo disponibilidad) |

Las cámaras se identifican con `ot=2` (cámara) y su `oid` (ID visible en Agent DVR). Los errores se traducen a mensajes en español en `AgentAPIError`.

## Ajustes aplicados mediante el puente de configuración

| Ajuste de CCTV Setup | Archivo / clave | Motivo |
| --- | --- | --- |
| Ubicación de grabaciones | `config.json → MediaDirectories[ID].Entry` | No expuesto por la API REST |
| Retención (antigüedad/tamaño) | `MediaDirectories[ID].EnableManagement/MaxAge/MaxSize` | No expuesto por la API REST |
| Duración de segmentos | `objects.json → cameras[].recorder.maxrecordtime` | No expuesto por la API REST |
| Calidad de grabación | `objects.json → cameras[].recorder.quality` (0–10) | No expuesto por la API REST |
| Decodificador de vídeo (GPU/CPU) | `objects.json → cameras[].gpuNew.decoder` | No expuesto por la API REST |
| Vista 0 de Agent DVR (opcional) | `objects.json → UserSettings.entries[0].Views` | No expuesto por la API REST |

Procedimiento (`ConfigBridge.apply`):

1. Lectura previa y simulación del cambio. Si `objects.json` no coincide con la lista de cámaras de la API (escritura perezosa), se continúa aunque la simulación no detecte cambios.
2. Comprobación de permisos de escritura.
3. Detener servicio (`systemctl stop` / `sc stop`) y esperar a que la API caiga.
4. Backup ZIP en `backups/agent-config-<fecha>-<motivo>.zip` (se conservan 30).
5. Releer JSON con el servicio detenido, aplicar el mutador, serializar, validar con `json.loads`.
6. Escribir cada archivo (directo si hay permisos; `sudo -n`/`pkexec` en Linux; en Windows requiere Setup elevado).
7. Iniciar servicio y esperar a la API (45 s).
8. Verificación opcional; si falla, rollback y reinicio.
9. Devolver cambios aplicados y ruta del backup.

### Migración de grabaciones al cambiar la ubicación

Con el servicio detenido, antes de escribir `config.json`, se mueven las subcarpetas `video/`, `audio/` y `grabs/` de la ubicación anterior a la nueva. Si el destino ya tiene archivos con el mismo nombre no se sobrescriben (se renombran como `nombre_migradoN.ext`). Si el usuario no tiene permisos se intenta la vía privilegiada (`sudo -n`/`pkexec` en Linux; UAC en Windows). Si se desmarca «mover grabaciones existentes», sólo se cambia `Entry` y los archivos antiguos quedan donde estaban.

## Modelo de datos compartido (`config.json`)

```json
{
  "schema": 1,
  "configured": true,
  "agent": {"install_dir": "…", "port": 8090, "base_url": "http://127.0.0.1:8090", "host": "127.0.0.1", "service_name": "…"},
  "api_username": "",
  "api_password_enc": "fernet:… | dpapi:…",
  "cameras": [{"oid": 2, "name": "Camera 2", "enabled": true, "source": "rtsp"}],
  "storage": {"directory_id": 0, "path": "…", "retention_days": 7, "custom_days": 0, "max_size_gb": 0, "management_enabled": false},
  "recording": {"segment_minutes": 15, "quality": "media", "devices": {"2": "detect"}},
  "viewer": {"fullscreen": true, "autostart": false, "audio": true},
  "video": {"decoder": "auto"},
  "last_agent_version": "8.4.5.0",
  "first_run_done": true
}
```

`api_password` nunca se serializa en claro: al guardar se cifra en `api_password_enc`; al cargar se descifra en memoria.

## Mapeo de valores

- **Modos**: `constant` ↔ `recordmode 6`; `detect` ↔ `recordmode 0` (también se muestran como detect 1/4/5); `manual` ↔ `recordmode 2`; `3` (Disabled) se muestra como manual.
- **Calidad**: Alta=8, Media=5, Baja=3 (escala 0–10 de `recorder.quality`).
- **Segmentos**: 5/10/15/30/60 min ↔ 300/600/900/1800/3600 s.
- **Retención**: días × 24 = `MaxAge` (horas); GB × 1024 = `MaxSize` (MB); 0 = sin límite.
- **Decodificador**: `auto` = mantener el valor actual de Agent DVR; `gpu` = `GPU` (hardware); `cpu` = `CPU` (software).

## Actualizaciones

`cctv/updater.py` consulta `https://api.github.com/repos/MAFY284/EZ-Agent-DVR/releases/latest`, compara versiones semánticas (`v1.2.3`) y elige el ZIP que contiene `linux` o `windows` en el nombre. En ejecutables descarga el ZIP, lo valida y lanza un script desacoplado que espera al cierre de la app, extrae, copia `CCTV-Setup`/`CCTV-Viewer` sobre la carpeta de instalación y relanza CCTV Setup. En código fuente ejecuta `git fetch --tags origin` + `git pull --ff-only origin main`.
