@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0\.."

for /f %%v in ('python packaging\get_version.py') do set VERSION=%%v

if not exist ".venv\Scripts\python.exe" (
  echo Creando entorno virtual...
  python -m venv .venv || py -3 -m venv .venv
)
call .venv\Scripts\activate.bat
python -m pip install -q --upgrade pip
python -m pip install -q -r requirements-build.txt || goto :error
python packaging\make_icons.py || goto :error

if exist build\pyinstaller rmdir /s /q build\pyinstaller
if exist dist\CCTV-Desktop rmdir /s /q dist\CCTV-Desktop

echo Compilando CCTV Setup...
pyinstaller --noconfirm --clean --distpath dist\CCTV-Desktop --workpath build\pyinstaller packaging\cctv_setup.spec || goto :error
echo Compilando CCTV Viewer...
pyinstaller --noconfirm --clean --distpath dist\CCTV-Desktop --workpath build\pyinstaller packaging\cctv_viewer.spec || goto :error

copy /Y scripts\windows\LEEME.txt dist\CCTV-Desktop\LEEME.txt >nul
copy /Y scripts\windows\Instalar.bat dist\CCTV-Desktop\Instalar.bat >nul
copy /Y packaging\assets\icon.png dist\CCTV-Desktop\icon.png >nul
copy /Y packaging\assets\icon.ico dist\CCTV-Desktop\icon.ico >nul

set "ZIPNAME=EZ-Agent-DVR-%VERSION%-Windows.zip"
if exist "dist\%ZIPNAME%" del /f /q "dist\%ZIPNAME%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "Set-Location 'dist'; Compress-Archive -Path 'CCTV-Desktop' -DestinationPath '%ZIPNAME%' -CompressionLevel Optimal -Force" || goto :error
echo.
echo Listo: dist\%ZIPNAME%
exit /b 0

:error
echo.
echo ERROR: la compilacion ha fallado.
exit /b 1
