# Guía de usuario de CCTV Desktop

## 1. Antes de empezar

1. Instala **Agent DVR** con su instalador oficial (`AgentDVRSetup.exe`). En Windows queda en `C:\Program Files\Agent` y como servicio **Agent**; en Linux suele quedar en `/opt/AgentDVR` con `AgentDVR.service`. Comprueba que `http://127.0.0.1:8090` abre la interfaz de Agent DVR.
2. Descarga el ZIP de CCTV Desktop desde la página de releases del repositorio y descomprímelo.

## 2. Primera ejecución de CCTV Setup

- **Windows:** doble clic en `Instalar.bat` (crea accesos directos y abre CCTV Setup) o ejecuta `CCTV-Desktop\CCTV-Setup\CCTV-Setup.exe`.
- **Linux:** ejecuta `CCTV-Desktop/CCTV-Setup/CCTV-Setup` (o `Instalar.sh`).

Si es la primera vez, aparece el asistente:

1. **Servidor Agent DVR** — se detecta automáticamente la instalación y el puerto. Si Agent DVR está detenido, pulsa «Iniciar Agent DVR». Cuando la conexión sea correcta, pulsa «Continuar».
2. **Almacenamiento y retención** — acepta la carpeta detectada o pulsa «Elegir otra carpeta…». Elige cuántos días conservar las grabaciones (1, 3, 7, 15, 30 o personalizado; desactivable) y, si quieres, un tamaño máximo en GB. Al finalizar, si cambiaste algo, Agent DVR se reinicia unos segundos y las grabaciones existentes se mueven a la nueva carpeta.
3. **Cámaras** — verás las cámaras que ya tenga Agent DVR (por ejemplo tu Tapo C500). Pulsa «Agregar cámara…» para añadir más. Pulsa «Finalizar y guardar».

Al terminar se abre la ventana principal de CCTV Setup y puedes pulsar **«Abrir CCTV Viewer»** en la barra lateral.

## 3. Agregar una cámara Tapo C500 (ejemplo)

1. En la tarjeta de la cámara Tapo, activa **Configuración avanzada → Cuenta de cámara** y crea un usuario/contraseña para RTSP. Anota la IP local de la cámara (por ejemplo `192.168.3.16`).
2. En CCTV Setup → **Cámaras** → **Agregar cámara**:
   - Nombre: `Entrada` (o el que quieras).
   - Tipo de conexión: `Cámara IP (RTSP / HTTP)`.
   - IP: `192.168.3.16`; Puerto: `554`; Usuario y contraseña de la cámara.
   - Ruta del flujo principal: `/stream1` (alta calidad, para grabar).
   - Ruta del flujo secundario: `/stream2` (baja calidad, para ver en directo).
   - Calidad de transmisión: `Recomendada — subflujo en directo, flujo principal para grabar`.
   - Pulsa **«Probar conexión»**: debe mostrar «Conexión RTSP correcta (2 pistas…)».
   - Pulsa **«Agregar cámara»**.
3. La cámara aparece en la lista. El modo de grabación inicial es «Por movimiento»; cámbialo en **Grabaciones** si lo deseas.
4. Si ya tenías la cámara en Agent DVR (como la Tapo C500 de este equipo) no hace falta volver a agregarla: aparece automáticamente y puedes editarla con doble clic.

> Para cámaras ONVIF elige «Cámara ONVIF», escribe la dirección `http://IP:puerto/onvif/device_service` (o pulsa «Buscar dispositivos ONVIF en la red»), usuario y contraseña. Las cámaras ONVIF ya creadas sólo se pueden renombrar/activar desde CCTV Setup; para cambiar su dirección ONVIF hay que eliminarlas y volver a agregarlas.

## 4. Secciones de CCTV Setup

### Cámaras
- **Editar**: nombre, IP/puerto/rutas, usuario/contraseña, URLs RTSP manuales, calidad de transmisión, notas y estado activado.
- **Probar conexión**: prueba RTSP (Basic o Digest) u ONVIF contra la cámara seleccionada.
- **Activar / Desactivar**: usa la API de Agent DVR (`switchOn`/`switchOff`).
- **Eliminar**: quita la cámara de Agent DVR (no borra los archivos de grabaciones ya guardados).
- **Sincronizar vista de Agent DVR**: opcional; guarda la vista 0 de Agent DVR con las cámaras activadas (reinicia el servicio). CCTV Viewer no lo necesita.

### Almacenamiento
- Muestra unidad, ruta, espacio total/usado/disponible y barra de uso.
- **Cambiar ubicación…**: explorador nativo. Puedes optar por mover las grabaciones existentes (recomendado). Se crea copia de seguridad y se reinicia Agent DVR.
- **Retención automática**: 1, 3, 7, 15, 30 días o personalizada; límite máximo en GB (0 = sin límite). **Guardar retención** aplica los límites en Agent DVR; **Ejecutar gestión de almacenamiento ahora** pide a Agent DVR que los aplique de inmediato.

### Grabaciones
- **Ajustes globales**: duración de segmento (5, 10, 15, 30, 60 minutos) y calidad (Alta/Media/Baja). Se aplican a todas las cámaras con copia de seguridad y reinicio del servicio.
- **Por dispositivo**: elige Continua 24/7, Por movimiento o No grabar (manual) para cada cámara y pulsa **Guardar modos de grabación**. Se aplica al instante sin reiniciar.

### Configuración general
- Servidor (host/puerto), credenciales de API opcionales, **Reproducción de vídeo** (decodificador de las cámaras: Automático = mantener el valor actual de Agent DVR, GPU o CPU; aplicar GPU/CPU crea copia de seguridad y reinicia Agent DVR unos segundos), preferencias de CCTV Viewer, inicio automático con la sesión, copias de seguridad (crear, listar, restaurar) y **Actualizaciones**.

### Estado del sistema
- Estado del servicio y botones Iniciar/Detener/Reiniciar (detener interrumpe grabaciones hasta que lo vuelvas a iniciar).
- Recursos (CPU, RAM, disco), estado de cada cámara, número/tamaño de grabaciones y actividad reciente.

## 5. Uso diario: CCTV Viewer

- Doble clic en **CCTV Viewer** (escritorio, menú Inicio o `CCTV-Desktop/CCTV-Viewer/CCTV-Viewer`).
- Se abre directamente a pantalla completa con la vista en directo y el **audio activado desde el primer momento**; no hay que configurar nada.
- **Atajos**: `F11` pantalla completa; `Esc` salir de pantalla completa; `Ctrl+Q` cerrar. Lleva el ratón a la esquina superior derecha para ver los botones «Salir de pantalla completa» y «Cerrar».
- Si Agent DVR estaba detenido, el visor lo arranca; si se cae mientras ves las cámaras, muestra un aviso y lo relanza automáticamente.
- Si añades o quitas cámaras en CCTV Setup con el visor abierto, la vista se actualiza en unos segundos.
- Cerrar CCTV Viewer no detiene Agent DVR: las grabaciones continúan.

## 6. Copias de seguridad

- Se crea una copia automática antes de cada cambio de configuración de Agent DVR y al detectar que Agent DVR se ha actualizado.
- **Configuración general → Copias de seguridad**: «Crear copia de seguridad ahora», «Restaurar copia seleccionada», «Abrir carpeta de copias».
- Las copias están en el directorio compartido (`backups/`) y contienen credenciales de cámaras: no las compartas.

## 7. Actualizar CCTV Desktop

- **Configuración general → Actualizaciones → Buscar actualizaciones**. Si hay una versión nueva en GitHub, pulsa **Actualizar**.
- En los ejecutables, la aplicación se cierra, se reemplazan los programas y se vuelve a abrir; la configuración y las grabaciones no se tocan.
- En código fuente se ejecuta `git pull --ff-only`.

## 8. Solución de problemas

| Síntoma | Qué revisar |
| --- | --- |
| «No se encontró Agent DVR» | Instálalo o en Configuración general pulsa «Detectar automáticamente»; comprueba la carpeta de instalación. |
| «Agent DVR no responde» | Estado del sistema → Iniciar servicio; revisa que el puerto detectado coincida con `current_port.txt` de Agent DVR. |
| «Credenciales de la API rechazadas» | Si activaste «Proteger API» en Agent DVR, escribe un usuario administrador y su contraseña en Configuración general → Acceso a la API. |
| La cámara aparece «Desconectada» | Prueba conexión en Cámaras; verifica IP, usuario/contraseña RTSP y que la cámara admita RTSP. |
| La imagen en directo parpadea o muestra destellos/franjas verdes | En Configuración general → Reproducción de vídeo elige **CPU (software)** y pulsa «Guardar y aplicar decodificador». |
| No se oye el audio en CCTV Viewer | Comprueba el volumen del sistema y de la cámara; CCTV Viewer activa el audio automáticamente al arrancar. |
| La retención no borra todavía | Agent DVR revisa el almacenamiento cada 60 min; pulsa «Ejecutar gestión de almacenamiento ahora». |
| Error de permisos al cambiar almacenamiento/grabación | En Windows, ejecuta CCTV Setup como administrador (el acceso directo ya lo hace); en Linux necesita `sudo` o `pkexec`. |
| El registro | `CCTVDesktop/logs/cctv-desktop.log` dentro del directorio compartido de configuración. |
