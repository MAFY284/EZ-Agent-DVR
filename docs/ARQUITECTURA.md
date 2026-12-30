# Arquitectura de CCTV Desktop

## Visión general

```
┌──────────────────────────── CCTV Setup ────────────────────────────┐
│  MainWindow (PySide6)                                              │
│   ├─ Cámaras        CameraDialog (RTSP/ONVIF, prueba de conexión)  │
│   ├─ Almacenamiento QFileDialog nativo + retención                 │
│   ├─ Grabaciones    modos por dispositivo + segmento/calidad       │
│   ├─ Configuración  servidor, API cifrada, visor, backups, updates │
│   └─ Estado         servicio, recursos, cámaras, actividad         │
└───────────────┬────────────────────────────────────────────────────┘
                │ SetupContext (config compartida + cliente + servicio + puente)
┌───────────────▼────────────────────────────────────────────────────┐
│                         cctv (núcleo)                              │
│  paths.py        detección de Agent DVR, puerto, discos, rutas OS  │
│  appconfig.py    config.json compartido con secretos cifrados      │
│  security.py     DPAPI (Windows) / Fernet (Linux, macOS)           │
│  agent/client.py API HTTP oficial de Agent DVR                     │
│  agent/service.py systemd / servicio Windows / proceso Agent.exe   │
│  agent/bridge.py ajustes no expuestos por la API (stop→backup→…→start) │
│  agent/inventory.py lectura de objects.json/config.json            │
│  agent/rtsp.py   construcción/probe RTSP (Basic/Digest) y ONVIF    │
│  updater.py      releases GitHub: comprobar, descargar, aplicar    │
└───────────────┬────────────────────────────────────────────────────┘
                │
┌───────────────▼────────────── CCTV Viewer ─────────────────────────┐
│  main.py    bloqueo de instancia, splash, arranque, errores claros  │
│  startup.py config → detectar Agent → arrancar servicio → cámaras  │
│  window.py  QWebEngineView a pantalla completa + overlays + salud  │
│  kiosk.py   CSS/JS inyectados en la UI nativa de Agent DVR         │
└───────────────┬────────────────────────────────────────────────────┘
                │ Qt WebEngine (perfil persistente)
                ▼
        http://127.0.0.1:<puerto>/?viewIndex=0&playaudio=true   (interfaz nativa de Agent DVR)
```

## Aplicaciones independientes, configuración compartida

- `CCTV-Setup` y `CCTV-Viewer` son dos ejecutables PyInstaller separados (carpetas `CCTV-Setup/` y `CCTV-Viewer/` dentro de `CCTV-Desktop/`).
- Comparten `config.json` en el directorio del usuario (ver README). Setup escribe; Viewer lee y actualiza el espejo de cámaras/última versión.
- No se duplica Agent DVR: ambos hablan con la misma instalación local y el mismo puerto detectado.

## Flujo de CCTV Setup

1. **Detección**: `paths.detect_agent_install()` busca rutas específicas de la plataforma (unidad systemd en Linux; `Program Files`, `LOCALAPPDATA`, registro de desinstalación en Windows), lee `current_port.txt`/`port.txt`/`config.json`.
2. **Primera ejecución**: si `configured` es falso se abre `FirstRunWizard` (3 pasos). Al finalizar guarda la configuración y crea backup si Agent cambió de versión.
3. **Cámaras**: la tabla combina la API (`loadobjects`) con la configuración local; las altas/ediciones usan `addCamera`/`addOnvif` y se superponen en memoria hasta que Agent vuelca `objects.json` (escritura perezosa).
4. **Cambios que requieren el puente**: la UI pide confirmación, ejecuta la operación en un `QThread` (diálogo de progreso) y muestra el resultado y el nombre de la copia de seguridad.
5. **Configuración general**: las credenciales se cifran al guardar; los backups se listan y restauran desde la propia tarjeta.

## Flujo de CCTV Viewer

1. Bloqueo `viewer.lock` (evita duplicados; se libera al salir).
2. Si no hay configuración: mensaje claro + botón «Abrir CCTV Setup».
3. `prepare_viewer()` en hilo: carga config, detecta Agent, comprueba API; si no responde llama a `ServiceManager.ensure_running()` y espera hasta 45 s; lee estado y versión; crea backup si cambió la versión de Agent; obtiene las cámaras activadas (XML + espejo de config) y su estado online.
4. Si no hay cámaras activadas: ofrece abrir CCTV Setup.
5. Se muestra `ViewerWindow` a pantalla completa (`config.viewer.fullscreen`): perfil WebEngine persistente, script de arranque que activa `autoplayAudio` antes de cargar la página (sobrevive a recargas), carga la UI nativa con `playaudio=true`, inyecta CSS/JS cada 1,5 s (fuerza audio sin silenciar, cierra modales, aplica vista 0 con las cámaras activadas).
6. `HealthWorker` cada 6 s: si la API cae, muestra aviso persistente y lanza `RecoveryWorker` (hasta 3 intentos de `ensure_running`); al volver recarga la página. Si cambia la lista de cámaras activadas, actualiza la vista en caliente.
7. Controles: `F11`, `Esc`, `Ctrl+Q`/`Ctrl+W`; botones ocultos que aparecen en la esquina superior derecha. Al cerrar no se toca el servicio.

## Decisiones de seguridad

- **Secretos**: `security.protect()` usa DPAPI en Windows; en Linux/macOS Fernet con clave propia en `secret.key` (permisos 0600). `config.json` se escribe con permisos 0600 en POSIX.
- **Contraseñas de cámaras**: las almacena Agent DVR; CCTV Setup las lee de `objects.json` sólo para mostrarlas enmascaradas y reenviarlas a la API; las URLs mostradas se redactan (`redact_url`).
- **Sin privilegios innecesarios**: Viewer no eleva privilegios salvo que necesite iniciar el servicio (Linux `sudo -n`/`pkexec`, Windows UAC). Setup en Windows lleva manifiesto `uac_admin` porque administra servicio y archivos de `Program Files`.
- **Puente con rollback**: cualquier fallo al escribir, arrancar o verificar restaura los JSON originales y reinicia Agent DVR.
- **Sin modificar binarios ni la base de datos** de grabaciones.

## Estructura del repositorio

```
cctv/                      paquete Python
  agent/                   cliente API, servicio, puente, inventario, RTSP
  setup_app/               CCTV Setup (ventana, páginas, diálogos, tema)
  viewer_app/              CCTV Viewer (arranque, ventana, kiosco)
  paths.py appconfig.py security.py autostart.py updater.py ui_icon.py
run_setup.py run_viewer.py lanzadores para código fuente y PyInstaller
packaging/                 specs PyInstaller, generador de iconos, assets
scripts/                   build Linux/Windows, instaladores y LEEME
tests/                     pruebas unitarias (unittest)
docs/                      este documento y el resto de la documentación
.github/workflows/         CI: tests + build Linux/Windows + release
```
