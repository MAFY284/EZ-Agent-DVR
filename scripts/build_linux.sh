#!/usr/bin/env bash
# Compila los dos ejecutables de CCTV Desktop para Linux y crea el ZIP de release.
# Uso: bash scripts/build_linux.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
cd "$ROOT"
VERSION="$(python3 packaging/get_version.py)"

if [ ! -x ".venv/bin/python" ]; then
  python3 -m venv --system-site-packages .venv
fi
.venv/bin/pip install -q --upgrade pip >/dev/null 2>&1 || true
.venv/bin/pip install -q -r requirements-build.txt

.venv/bin/python packaging/make_icons.py

rm -rf build/pyinstaller "dist/CCTV-Desktop"
.venv/bin/pyinstaller --noconfirm --clean --distpath dist/CCTV-Desktop --workpath build/pyinstaller packaging/cctv_setup.spec
.venv/bin/pyinstaller --noconfirm --clean --distpath dist/CCTV-Desktop --workpath build/pyinstaller packaging/cctv_viewer.spec

# Archivos de ayuda dentro del paquete
cp scripts/linux/Instalar.sh dist/CCTV-Desktop/Instalar.sh
cp scripts/linux/LEEME.txt dist/CCTV-Desktop/LEEME.txt
cp packaging/assets/icon.png dist/CCTV-Desktop/icon.png
chmod +x dist/CCTV-Desktop/Instalar.sh dist/CCTV-Desktop/CCTV-Setup/CCTV-Setup dist/CCTV-Desktop/CCTV-Viewer/CCTV-Viewer

ZIP="dist/EZ-Agent-DVR-${VERSION}-Linux.zip"
rm -f "$ZIP"
.venv/bin/python - "$ROOT/dist" "$ZIP" <<'PY'
import sys, zipfile
from pathlib import Path
dist = Path(sys.argv[1])
zip_path = Path(sys.argv[2])
root = dist / "CCTV-Desktop"
with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
    for p in sorted(root.rglob("*")):
        if p.is_file() or p.is_symlink():
            # Conservar permisos de ejecución en el ZIP
            zf.write(p, p.relative_to(dist).as_posix())
print("ZIP:", zip_path)
PY
echo "Listo: $ROOT/$ZIP ($(du -h "$ZIP" | cut -f1))"
