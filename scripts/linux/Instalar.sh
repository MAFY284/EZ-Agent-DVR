#!/usr/bin/env bash
# Instalación opcional por usuario en ~/.local/opt/cctv-desktop
set -euo pipefail
SRC="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
DEST="$HOME/.local/opt/cctv-desktop"
APPS="$HOME/.local/share/applications"
mkdir -p "$DEST" "$APPS"
cp -a "$SRC/CCTV-Setup" "$SRC/CCTV-Viewer" "$DEST/"
chmod +x "$DEST/CCTV-Setup/CCTV-Setup" "$DEST/CCTV-Viewer/CCTV-Viewer"
if [ -f "$SRC/icon.png" ]; then
  cp "$SRC/icon.png" "$DEST/icon.png"
fi

cat > "$APPS/cctv-setup.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=CCTV Setup
Comment=Configuración de CCTV Desktop (Agent DVR)
Exec=$DEST/CCTV-Setup/CCTV-Setup
Icon=$DEST/icon.png
Terminal=false
Categories=AudioVideo;Video;Security;
EOF

cat > "$APPS/cctv-viewer.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=CCTV Viewer
Comment=Vigilancia en directo (Agent DVR)
Exec=$DEST/CCTV-Viewer/CCTV-Viewer
Icon=$DEST/icon.png
Terminal=false
Categories=AudioVideo;Video;Security;
EOF
update-desktop-database "$APPS" >/dev/null 2>&1 || true
echo "Instalado en $DEST"
echo "Lanza CCTV Setup desde el menú de aplicaciones o con: $DEST/CCTV-Setup/CCTV-Setup"
echo "Lanza CCTV Viewer con: $DEST/CCTV-Viewer/CCTV-Viewer"
