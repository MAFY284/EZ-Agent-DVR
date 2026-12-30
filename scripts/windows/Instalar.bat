@echo off
setlocal
set "SRC=%~dp0"
set "DEST=%LOCALAPPDATA%\Programs\CCTV Desktop"

echo ============================================================
echo  Instalando CCTV Desktop en:
echo    %DEST%
echo ============================================================
if not exist "%DEST%" mkdir "%DEST%"
if exist "%DEST%\CCTV-Setup" rmdir /s /q "%DEST%\CCTV-Setup"
if exist "%DEST%\CCTV-Viewer" rmdir /s /q "%DEST%\CCTV-Viewer"
xcopy "%SRC%CCTV-Setup" "%DEST%\CCTV-Setup\" /E /I /Y /Q >nul
if errorlevel 1 goto :error
xcopy "%SRC%CCTV-Viewer" "%DEST%\CCTV-Viewer\" /E /I /Y /Q >nul
if errorlevel 1 goto :error
if exist "%SRC%icon.png" copy /Y "%SRC%icon.png" "%DEST%\icon.png" >nul
if exist "%SRC%icon.ico" copy /Y "%SRC%icon.ico" "%DEST%\icon.ico" >nul

powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = New-Object -ComObject WScript.Shell; $dest = Join-Path $env:LOCALAPPDATA 'Programs\CCTV Desktop'; $desk = [Environment]::GetFolderPath('Desktop'); $prog = [Environment]::GetFolderPath('Programs'); $icon = Join-Path $dest 'icon.ico'; $items = @(@((Join-Path $desk 'CCTV Setup.lnk'), 'CCTV-Setup\CCTV-Setup.exe'), @((Join-Path $desk 'CCTV Viewer.lnk'), 'CCTV-Viewer\CCTV-Viewer.exe'), @((Join-Path $prog 'CCTV Setup.lnk'), 'CCTV-Setup\CCTV-Setup.exe'), @((Join-Path $prog 'CCTV Viewer.lnk'), 'CCTV-Viewer\CCTV-Viewer.exe')); foreach ($it in $items) { $s = $ws.CreateShortcut($it[0]); $s.TargetPath = Join-Path $dest $it[1]; $s.WorkingDirectory = Split-Path $s.TargetPath; if (Test-Path $icon) { $s.IconLocation = $icon + ',0' }; $s.Description = 'CCTV Desktop - EZ Agent DVR'; $s.Save() }"
if errorlevel 1 (
  echo Aviso: no se pudieron crear los accesos directos, pero la aplicacion quedo instalada.
)

echo.
echo Instalacion completada.
echo   CCTV Setup:  %DEST%\CCTV-Setup\CCTV-Setup.exe
echo   CCTV Viewer: %DEST%\CCTV-Viewer\CCTV-Viewer.exe
echo.
echo Abriendo CCTV Setup...
start "" "%DEST%\CCTV-Setup\CCTV-Setup.exe"
exit /b 0

:error
echo.
echo ERROR: no se pudo copiar la aplicacion. Cierra cualquier instancia abierta e intentalo de nuevo.
pause
exit /b 1
