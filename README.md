# CCTV Desktop — EZ Agent DVR

Sistema de videovigilancia de escritorio **extremadamente sencillo** para el usuario final, construido sobre **Agent DVR** como motor interno. Dos aplicaciones independientes comparten configuración y una única instalación de Agent DVR:

| Aplicación | Uso | Cómo se abre |
| --- | --- | --- |
| **CCTV Setup** | Configuración inicial y administración (cámaras, almacenamiento, grabaciones, copias, actualizaciones) | `CCTV-Setup` / `CCTV-Setup.exe` |
| **CCTV Viewer** | Uso diario: doble clic y las cámaras en directo a pantalla completa | `CCTV-Viewer` / `CCTV-Viewer.exe` |

El usuario final **no necesita abrir un navegador, escribir IPs ni entrar en Agent DVR**. CCTV Viewer comprueba Agent DVR, lo arranca si está detenido, espera a la API, comprueba las cámaras y abre la vista nativa de Agent DVR en una ventana dedicada sin barras del navegador ni controles de administración.

---

## ⬇️ Descargar y ejecutar (sin compilar)

Ve a la pestaña **[Releases](../../releases/latest)** y descarga el ZIP de tu sistema:

- **Windows 10/11:** `EZ-Agent-DVR-<versión>-Windows.zip`
- **Linux x86_64:** `EZ-Agent-DVR-<versión>-Linux.zip`

### Windows 10 / 11

1. Descomprime el ZIP.
2. Haz doble clic en **`Instalar.bat`**. Copia las aplicaciones a `%LOCALAPPDATA%\Programs\CCTV Desktop` y crea los accesos directos **CCTV Setup** y **CCTV Viewer** en el Escritorio y el menú Inicio. Al terminar abre CCTV Setup.
3. En la primera ejecución, CCTV Setup abre un asistente de 3 pasos: **servidor Agent DVR → almacenamiento/retención → cámaras**.
4. Pulsa **«Abrir CCTV Viewer»**. A partir de ahí, el uso diario es doble clic en **CCTV Viewer**.

> También puedes ejecutar directamente `CCTV-Desktop\CCTV-Setup\CCTV-Setup.exe` sin instalar. CCTV Setup pide permisos de administrador (UAC) porque necesita controlar el servicio de Windows de Agent DVR y escribir en `C:\Program Files\Agent` cuando corresponde.

**Requisito:** Agent DVR instalado (instalador oficial `AgentDVRSetup.exe`, por defecto en `C:\Program Files\Agent`, servicio de Windows **Agent**, puerto **8090**). CCTV Desktop no duplica ni reinstala Agent DVR.

### Linux

```bash
unzip EZ-Agent-DVR-<versión>-Linux.zip
chmod +x CCTV-Desktop/Instalar.sh && ./CCTV-Desktop/Instalar.sh
# o sin instalar:
./CCTV-Desktop/CCTV-Setup/CCTV-Setup
```

**Requisito:** Agent DVR instalado (por ejemplo en `/opt/AgentDVR` con `AgentDVR.service` en systemd) y accesible en `http://127.0.0.1:8090`.

---

## ✨ Qué hace CCTV Setup

Interfaz moderna en español, con cinco secciones:

- **Cámaras** — agregar, editar, eliminar, activar/desactivar y probar conexión de cámaras IP (RTSP/HTTP) y ONVIF. Nombre personalizado, IP, puerto, usuario, contraseña, rutas o URLs RTSP manuales, calidad de transmisión (subflujo recomendado / flujo principal / baja), descubrimiento WS-Discovery de dispositivos ONVIF y prueba real RTSP (DESCRIBE con Basic/Digest) u ONVIF.
- **Almacenamiento** — ubicación de grabaciones con explorador nativo (`QFileDialog`), unidad, ruta, espacio total/usado/disponible, cambio de ubicación **moviendo las grabaciones existentes** (misma ID de directorio de Agent DVR para no romper el índice), retención automática (1, 3, 7, 15, 30 días o personalizada) y límite máximo de almacenamiento. La eliminación la hace **siempre Agent DVR** mediante su gestor de almacenamiento; la aplicación nunca borra grabaciones directamente.
- **Grabaciones** — modo por dispositivo (Continua 24/7, Por movimiento, No grabar/manual) aplicado al instante con la API oficial; duración de segmentos (5, 10, 15, 30, 60 min) y calidad de grabación (Alta/Media/Baja) para todas las cámaras.
- **Configuración general** — detección del servidor y puerto, credenciales de API cifradas, **decodificador de vídeo** por cámara (Automático/GPU/CPU; CPU evita parpadeos verdes por aceleración por hardware), preferencias de CCTV Viewer, inicio automático con la sesión, **copias de seguridad** (automáticas antes de cada cambio y al detectar actualizaciones de Agent DVR, restauración incluida) y **actualizaciones desde GitHub**.
- **Estado del sistema** — servicio (iniciar/detener/reiniciar), recursos (CPU, RAM, disco), estado de cada cámara, resumen de grabaciones, ejecución inmediata de la gestión de almacenamiento y registro de actividad.

Toda la configuración persiste en un directorio compartido:

| Plataforma | Directorio |
| --- | --- |
| Windows | `%LOCALAPPDATA%\CCTVDesktop` |
| Linux | `$XDG_CONFIG_HOME/cctv-desktop` (o `~/.config/cctv-desktop`) |
| macOS | `~/Library/Application Support/CCTVDesktop` |

Las credenciales de la API se guardan **cifradas** (DPAPI del usuario en Windows, Fernet con clave 0600 en Linux/macOS) y nunca se escriben en claro ni en los registros.

## ✨ Qué hace CCTV Viewer

1. Comprueba la configuración compartida; si no existe, ofrece abrir CCTV Setup.
2. Localiza Agent DVR (rutas y puerto automáticos por plataforma).
3. Comprueba la API; si el servicio está detenido intenta iniciarlo (systemd en Linux; `sc`/UAC y, como alternativa, `Agent.exe` en segundo plano en Windows) y espera a que responda.
4. Comprueba las cámaras activadas.
5. Abre la **interfaz nativa de Agent DVR** dentro de Qt WebEngine en modo kiosco: pantalla completa, sin barras del navegador, sin menús ni controles de configuración, con todas las cámaras activadas en cuadrícula automática (una sola cámara ocupa todo el espacio). El **audio se inicia siempre activado** (también si Agent DVR recarga la página al cerrar el diálogo inicial de idioma).
6. Si una cámara falla, Agent DVR muestra su estado (Desconectada/Conectando) sin bloquear las demás; CCTV Viewer muestra avisos discretos y se recupera automáticamente si Agent DVR se cae o hay que reiniciarlo.
7. Al cerrar CCTV Viewer **nunca se detiene Agent DVR**.

Atajos: `F11` alterna pantalla completa, `Esc` sale de pantalla completa, `Ctrl+Q` cierra. Los botones «Salir de pantalla completa» y «Cerrar» aparecen al llevar el ratón a la esquina superior derecha. No se duplican instancias del visor (bloqueo en el directorio compartido).

---

## 🔄 Actualizaciones desde GitHub

En **CCTV Setup → Configuración general → Actualizaciones**:

- **Buscar actualizaciones** consulta la última release de `MAFY284/EZ-Agent-DVR` y compara con la versión instalada.
- Si hay una versión más reciente, **Actualizar a vX**:
  - en los ejecutables empaquetados descarga el ZIP de la release para tu plataforma, lanza un script que espera a que la aplicación se cierre, sustituye `CCTV-Setup` y `CCTV-Viewer` y vuelve a abrir CCTV Setup (no toca tu configuración, cámaras ni grabaciones);
  - en ejecución desde código fuente hace `git fetch --tags` + `git pull --ff-only` sobre la rama `main`.
- Antes de actualizar Agent DVR (lo detecta CCTV Setup o CCTV Viewer por cambio de versión) se crea automáticamente una copia de seguridad de `Media/XML`.

También puedes actualizar el código manualmente:

```bash
git pull --ff-only origin main
```

---

## 🏗️ Arquitectura (resumen)

```
┌────────────────────┐      ┌────────────────────┐
│ CCTV Setup (Qt)    │      │ CCTV Viewer (Qt)   │
│  · páginas         │      │  · Qt WebEngine    │
│  · diálogos        │      │  · kiosco CSS/JS   │
└─────────┬──────────┘      └─────────┬──────────┘
          │  config.json compartido   │
          │  (cifrado de secretos)    │
          └─────────────┬─────────────┘
                        │
            ┌───────────▼───────────┐
            │   cctv.agent          │
            │  client.py  (API REST)│──► http://127.0.0.1:8090  (Agent DVR)
            │  service.py (servicio)│──► systemd / servicio Windows
            │  bridge.py  (config)  │──► Media/XML con servicio DETENIDO
            │  rtsp.py    (pruebas) │──► RTSP / ONVIF directo a cámaras
            └───────────────────────┘
```

- **Agent DVR** sigue siendo el único motor y la única instalación. No se duplica, no se parchea y no se tocan binarios.
- **API oficial** (`/command/*`, `/q/*` documentados en <https://ispysoftware.github.io/Agent_API/>) para todo lo que expone: agregar/editar cámaras (`addCamera`, `addOnvif`), `setUri`, `setname`, `switchOn/Off`, modos de grabación, `runStorageMgmt`, estado, recursos, grabaciones, etc.
- **Puente de configuración** (`bridge.py`) sólo para los ajustes que la API REST no expone (ubicación de almacenamiento, retención, `recorder.maxrecordtime`, `recorder.quality`, decodificador `gpuNew.decoder`, vista 0). Sigue el procedimiento indicado por la documentación oficial de Agent DVR: detener el servicio, copia de seguridad ZIP, editar sólo las claves necesarias, validar, iniciar, esperar a la API y verificar; con **restauración automática** si algo falla.
- **Vista de CCTV Viewer**: en lugar de depender de la vista guardada en Agent DVR, al cargar la web nativa se usa el objeto `window.agent` de la propia interfaz para poner en la vista 0 todas las cámaras activadas y ocultar los controles con CSS inyectado. No se modifica ningún archivo de la interfaz de Agent DVR.

Más detalles en [`docs/ANALISIS_AGENT_DVR.md`](docs/ANALISIS_AGENT_DVR.md), [`docs/ARQUITECTURA.md`](docs/ARQUITECTURA.md) y [`docs/API_Y_CONFIGURACION.md`](docs/API_Y_CONFIGURACION.md). Guía de uso en [`docs/GUIA_USUARIO.md`](docs/GUIA_USUARIO.md).

---

## 🧪 Desarrollo y compilación

Requisitos: Python 3.10+ (probado con 3.14 en Linux y 3.12 en CI), y en Linux `qt6-webengine` si usas el paquete PySide6 del sistema; con `pip install PySide6` las librerías WebEngine ya vienen incluidas.

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-build.txt

# Ejecutar desde código fuente
python run_setup.py
python run_viewer.py

# Pruebas unitarias
python -m unittest discover -s tests -v

# Compilar y empaquetar
bash scripts/build_linux.sh      # Linux  → dist/EZ-Agent-DVR-<v>-Linux.zip
scripts\build_windows.bat        # Windows → dist\EZ-Agent-DVR-<v>-Windows.zip
```

El flujo de GitHub Actions [`.github/workflows/build-release.yml`](.github/workflows/build-release.yml) ejecuta las pruebas, compila ambos ejecutables en Linux y Windows y publica los ZIP como assets de la release al empujar un tag `v*`.

### Estado de pruebas

- **Probado en vivo** en Linux (CachyOS/Arch, Python 3.14, PySide6 6.12.1, Qt WebEngine) contra **Agent DVR 8.4.5.0** con una **Tapo C500** ya registrada: detección, API, servicio systemd, arranque automático desde Viewer, vista en directo a pantalla completa con una y varias cámaras, cámara desconectada sin bloquear las demás, alta/edición/eliminación de cámaras, modos de grabación, duración de segmento/calidad, cambio de almacenamiento y retención con reinicio y verificación, sincronización de vista, copias de seguridad y ejecutables PyInstaller.
- **Windows 10/11**: rutas (`C:\Program Files\Agent`, `%LOCALAPPDATA%\CCTVDesktop`), servicio (`Agent`/`AgentDVR`/`Agent DVR` vía `sc.exe` + elevación UAC), DPAPI, `Instalar.bat`, accesos directos y compilación con PyInstaller están implementados según la documentación oficial de Agent DVR y se compilan en GitHub Actions (`windows-latest`). No fue posible ejecutar físicamente Windows 10 en el entorno de desarrollo Linux; si algo específico de tu equipo falla, abre un issue con el registro `%LOCALAPPDATA%\CCTVDesktop\logs\cctv-desktop.log`.

---

## 🔐 Seguridad y estabilidad

- Credenciales de API cifradas en reposo; nunca se registran en logs.
- RTSP/ONVIF se prueban directamente contra la cámara en la red local; no se abre ningún puerto a Internet.
- No se borran grabaciones directamente ni se detiene Agent DVR al cerrar Viewer.
- Copia de seguridad automática antes de cada cambio de configuración de Agent DVR y antes de actualizaciones; restauración automática en caso de error.
- Un solo proceso de Viewer (bloqueo) y una sola instalación de Agent DVR.

## 📄 Licencia

MIT — consulta [`LICENSE`](LICENSE).
