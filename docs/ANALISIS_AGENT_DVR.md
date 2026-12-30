# Análisis de Agent DVR (entorno de referencia)

Este documento resume la investigación realizada antes de programar CCTV Desktop. Se combinó el análisis de la instalación **Linux en funcionamiento** (entorno de desarrollo) con el instalador **Windows** descargado (`AgentDVRSetup.zip`) y la documentación oficial de iSpy/Agent DVR.

## 1. Versión y entorno analizado

| Dato | Valor observado |
| --- | --- |
| Agent DVR (Linux) | **8.4.5.0**, plataforma `Linux64` |
| Instalación Linux | `/opt/AgentDVR` (`Agent`, `AgentTray`, `TURN/turnserver`, `ffmpeg9.1-lgpl`) |
| Servicio Linux | `/etc/systemd/system/AgentDVR.service` (systemd), `ExecStart=/opt/AgentDVR/Agent`, `WorkingDirectory=/opt/AgentDVR`, `Restart=always`, usuario `root` |
| Puerto local | `8090` (`Media/XML/current_port.txt` y `port.txt`) |
| Configuración | `Media/XML/config.json`, `objects.json`, `layouts.json`, `NetworkDeviceList.json`, `fileDB.db3` |
| Cámara existente | Cámara ID 2 (Tapo C500) activada en `192.168.3.16:554` con flujo `rtsp://…/stream1` y credenciales propias; ID 1 es una cámara virtual desactivada |
| Grabaciones | `Media/WebServerRoot/Media/video/<carpeta>/…` (archivos `.mkv`, miniaturas, etc.) |

La configuración existente (cámara Tapo C500 incluida) **no se modificó de forma permanente** durante el desarrollo: las pruebas que necesitaron cambios usaron una cámara temporal y se restauró el estado original (se conserva además una copia en `backups/`).

## 2. Instalador Windows 10/11

`AgentDVRSetup.zip` contiene `AgentDVRSetup.exe` (396 784 bytes, firmado, **Nullsoft Install System v3.13**, `requireAdministrator`). Es un **instalador en línea**: incluye `verify-sig.ps1` (verificación de firma ECDSA P-256 del ZIP de release), `INetC.dll`, `nsisunz.dll`, `nsExec.dll` y `Uninstall.exe`; descarga el paquete de Agent DVR, lo verifica y lo instala.

Datos confirmados en la documentación oficial y en los metadatos del instalador:

- **Carpeta por defecto:** `C:\Program Files\Agent` (opción `/D=` en instalación silenciosa; también puede instalarse en otra ruta).
- **Ejecutables:** `Agent.exe`, `AgentTray.exe`, `Uninstall.exe`, scripts `agent-install-service.bat`, `agent-uninstall-service.bat`, `agent-reset*.bat`, actualizador.
- **Servicio de Windows:** aparece como **Agent** en `services.msc` / `sc.exe` (algunas versiones lo registran como `AgentDVR` o `Agent DVR`; CCTV Desktop sondea esos nombres).
- **Datos:** `C:\Program Files\Agent\Media\XML\config.json`, `objects.json`, `layouts.json`, `fileDB.db3`, `port.txt` / `current_port.txt`.
- **Instalación manual:** descomprimir el ZIP oficial y ejecutar `agent-install-service.bat`.
- **Opciones silenciosas:** `/S`, `/D=`, `/PORT=`, `/NOFIREWALL`.
- **Firewall:** reglas para acceso local; CCTV Desktop no abre puertos a Internet.
- **AgentTray:** aplicación de bandeja que puede iniciar/detener el servicio; no es necesaria para CCTV Desktop.

`AgentDVRSetup.exe` se descargó pero **no se ejecutó en Windows real** en este entorno Linux; el análisis de su estructura se hizo con `file`, `strings`, `7z` y la documentación oficial. Los ejecutables Windows de CCTV Desktop se compilan en GitHub Actions (`windows-latest`).

## 3. Cómo inicia y se detiene el servicio

### Linux (comprobado en vivo)

```bash
systemctl status AgentDVR.service
sudo systemctl stop AgentDVR.service
sudo systemctl start AgentDVR.service
```

- El proceso es `/opt/AgentDVR/Agent` (root) y levanta además `TURN/turnserver` como hijo.
- Parada ≈ 2 s; arranque hasta API disponible ≈ 3 s.
- Sin systemd, `Agent` puede ejecutarse directamente desde `/opt/AgentDVR`.
- Desde un usuario sin privilegios, CCTV Desktop intenta `systemctl` directamente, luego `sudo -n systemctl` y, si hay escritorio, `pkexec systemctl` (diálogo gráfico). Como último recurso lanza `Agent` en segundo plano.

### Windows (según documentación oficial)

El servicio se controla con `sc.exe` / `services.msc` (nombre `Agent` o similar) y, si no hay permisos, CCTV Desktop intenta elevar con PowerShell (`Start-Process -Verb RunAs`). Si no existe servicio, arranca `Agent.exe` en segundo plano (modo consola documentado en la guía de solución de problemas). Detener el servicio no es necesario para el uso normal; CCTV Viewer lo arranca si está detenido y nunca lo detiene al cerrarse.

## 4. API REST oficial

Documentación interactiva: <https://ispysoftware.github.io/Agent_API/> (OpenAPI/Swagger; en el servidor local `/command/getCapabilities` ofrece además un catálogo de 112 comandos con niveles `read/control/configure`).

- Base: `http://127.0.0.1:8090`.
- Familias: `/command/<nombre>` (comandos), `/q/<nombre>` (consultas y JSON más recientes), medios (`*.jpg`, `*.mjpg`, `*.mp4`…).
- Respuestas JSON con HTTP 200 incluso en error: `{"status":"ok"}`, `{"error":"…"}`, `{"status":"Command not found"}`.
- Autenticación opcional con Basic Auth si se activa «Proteger API»; por defecto en red local no requiere credenciales.
- Fechas: epoch ms; duración de grabaciones en *ticks* .NET para algunos campos.

### Endpoints utilizados por CCTV Desktop

| Uso | Endpoint |
| --- | --- |
| Estado / ping / capacidades / recursos | `/command/ping`, `/command/getStatus`, `/command/getCapabilities`, `/command/getSystemStats` |
| Dispositivos y estado en vivo | `/q/loadobjects`, `/command/getObjects`, `/q/getobjectstatus`, `/q/editobject` (formulario de lectura) |
| Alta de cámara IP / edición | `/command/addCamera` (con `ot=2&oid=<id>` modifica una existente) |
| Alta ONVIF | `/command/addOnvif` |
| URLs / nombre / encendido | `/command/setUri`, `/command/setname`, `/command/switchOn`, `/command/switchOff` |
| Eliminar dispositivo | `POST /q/deleteobject?ot=2&oid=<id>` (endpoint JSON que usa la propia web de Agent DVR) |
| Modos de grabación | `/command/recordConstant`, `/command/recordOnDetectOn`, `/command/recordOnAlertOn`, `/command/recordingOff`, `/command/record`, `/command/recordStop` |
| Almacenamiento | `/command/runStorageMgmt`, `/q/editstorage?ident=0` (lectura), `/q/loadobjects` (`directories`) |
| Grabaciones | `POST /q/files-window` |
| Sistema | `/command/arm`, `/command/disarm` |

### Ajustes que la API REST NO expone

Se comprobó que la API HTTP documentada **no** permite modificar:

- la ubicación de almacenamiento ni los límites de retención (`MediaDirectories` en `config.json`);
- la duración máxima de cada archivo (`recorder.maxrecordtime`) ni la calidad de grabación (`recorder.quality`, 0–10);
- la gestión de almacenamiento por dispositivo (`settings.storagemanagement`);
- las vistas guardadas (`UserSettings`/`Views` en `objects.json`).

La interfaz web oficial sí los cambia, pero lo hace por un canal de datos WebRTC privado (`savejson`), no por HTTP. Se probaron `/q/savejson`, `/q/editobject` por POST, `/api/editcamera.json` y `/api/editstorage.json`: los formularios son de sólo lectura por HTTP. `/q/editobject` y `/q/editstorage` se usan en CCTV Desktop únicamente para **leer** valores actuales.

## 5. Mecanismo oficial alternativo para esos ajustes

La FAQ oficial de Agent DVR («Edits to the configuration files are reverted») dice literalmente:

> Agent DVR owns the files in its Media/XML folder (objects.json, config.json and the others) and rewrites them from memory whenever a setting changes and on a regular schedule. … To change settings, use the web UI or the API. **If you must edit a file by hand, stop the Agent DVR service first, make the change, and start it again.**

CCTV Desktop sigue exactamente ese procedimiento en `cctv/agent/bridge.py`:

1. Comprueba si hay cambios reales (si `objects.json` está desfasado respecto a la API, no se fía del «no hay cambios»).
2. Detiene Agent DVR y espera a que la API deje de responder.
3. Crea una copia ZIP de `config.json`, `objects.json`, `layouts.json` y `NetworkDeviceList.json`.
4. Modifica **sólo** las claves necesarias, conservando el resto del JSON.
5. Valida el JSON y lo escribe de forma atómica (con `sudo -n`/`pkexec` en Linux o permisos de administrador en Windows; en Windows CCTV Setup se ejecuta con UAC).
6. Inicia Agent DVR, espera a la API (≤ 45 s) y verifica.
7. Ante cualquier error restaura los archivos originales y reinicia; el ZIP queda como copia adicional.

En las pruebas en vivo se verificó que tras este proceso Agent DVR muestra los nuevos valores (`/q/editobject`, `/q/editstorage`, `directories`) y que revertir restaura el estado original sin perder la cámara Tapo ni sus grabaciones.

## 6. Grabaciones: segmentos, calidad y retención

- **Segmentos:** `recorder.maxrecordtime` en segundos (valor observado 900 s = 15 min; la interfaz muestra la ayuda «Maximum time to record after the trigger before starting a new file»). CCTV Setup ofrece 5/10/15/30/60 min → 300/600/900/1800/3600 s. **No se implementan cortes externos**: es el propio motor de Agent DVR el que cierra y abre archivos.
- **Calidad:** `recorder.quality` es un deslizador 0–10 («Applies to encode only. Lower quality = smaller file sizes»). Mapeo de la aplicación: Alta = 8, Media = 5 (valor de fábrica), Baja = 3.
- **Modos:** `detector.recordmode`: `0` Detect, `1` Alert, `2` Manual, `3` Disabled, `4/5` Group Alert/Detect, `6` Constant. La API `recordConstant` / `recordOnDetectOn` / `recordingOff` cambia el modo al instante (comprobado: `recordMode` 6 y 2 en `/q/getobjectstatus`).
- **Retención:** Agent DVR tiene gestión de almacenamiento en dos niveles (ubicación y dispositivo), con **Max Size (MB)** y **Max Age (horas)**. CCTV Desktop configura el nivel de **ubicación** (`MediaDirectories[0].EnableManagement`, `MaxAge`, `MaxSize`), que es la opción que la documentación oficial recomienda para un límite compartido de todo el disco. La eliminación la ejecuta Agent DVR (cada `StorageCheckIntervalMinutes`, por defecto 60 min, o al llamar a `/command/runStorageMgmt`). Nunca se borran archivos desde CCTV Desktop.
- **Cambio de ubicación:** se conserva el mismo `ID` del directorio en `MediaDirectories` y se mueven (no se borran) las carpetas `video/`, `audio/` y `grabs/` a la nueva ruta; como `fileDB.db3` indexa por ID de directorio, las grabaciones siguen visibles. La interfaz permite desmarcar «mover» si se prefiere dejar los archivos antiguos donde estaban (no se pierden, pero Agent deja de listarlos).

## 7. Vistas y personalización de la pantalla inicial

- La web de Agent DVR es una SPA servida en `/` (no existe `/app/` en esta versión). Acepta `?viewIndex=N` y usa `#Live`. Las vistas de usuario están en `objects.json → UserSettings.entries[0].Views` (JSON como cadena); la vista 0 contiene `objects: [{oid, ot:2, position:1}, …]` y referencia un layout de cuadrícula (`layouts.json`, «1 Grid»).
- Añadir una cámara por API **no** la incluye en la vista 0. En su lugar, CCTV Viewer inyecta en la página nativa (Qt WebEngine) un pequeño script que usa el objeto global `window.agent` de la propia interfaz:
  - cierra los modales iniciales de idioma y bienvenida;
  - sustituye en memoria `window.agent.server.views[0].objects` por las cámaras activadas y llama a `live.startView(0)`;
  - oculta con CSS `#mainControls`, `#mainControls2`, `#tabControls`, `#navSystem`, `#sidebar`, etc.
  - Agent DVR dibuja la cuadrícula, los estados «Connecting/Off/Offline» y los indicadores de cámara; no se desarrolla otro motor de reproducción.
- La opción **«Sincronizar vista de Agent DVR»** en CCTV Setup escribe también la vista 0 en `objects.json` para que la interfaz de Agent DVR (si se abre con un navegador) muestre lo mismo; es opcional porque Viewer no depende de ella.
- Se probó en vivo: con una cámara activada ocupa toda la pantalla; con dos, la cuadrícula se divide en dos celdas y una cámara en «Connecting» no afecta a la otra.

## 8. Copias de seguridad y actualizaciones

- Antes de cada cambio por el puente de configuración se crea un ZIP en `backups/` (se conservan las últimas 30 copias).
- CCTV Setup guarda la última versión de Agent DVR vista (`last_agent_version`); si al arrancar detecta otra versión, crea automáticamente una copia con motivo «antes de actualización vX a vY».
- La restauración desde CCTV Setup detiene el servicio, escribe los JSON validados y lo reinicia.

## 9. Conclusiones de diseño

1. Windows es la plataforma principal: rutas, servicio, elevación y cifrado propios; Linux comparte la misma lógica mediante abstracciones en `cctv/paths.py` y `cctv/agent/service.py`.
2. Se prioriza siempre la API oficial; el puente de configuración queda acotado, auditado, con copia y rollback.
3. El visor reutiliza la interfaz nativa de Agent DVR con personalización en tiempo de ejecución (CSS/JS inyectados), sin tocar archivos internos.
4. El usuario final sólo ve dos programas: CCTV Setup (administración) y CCTV Viewer (doble clic → cámaras).
