#!/usr/bin/env bash
# Instala o CarVideo Converter para o usuario atual (nada de sudo, nada fora de ~).
# O executavel e' um LINK para o projeto: editar o .py aqui vale na hora.
set -euo pipefail

PROJETO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN="$HOME/.local/bin"
APPS="$HOME/.local/share/applications"
ICONES="$HOME/.local/share/icons/hicolor/scalable/apps"
ICONES_PNG="$HOME/.local/share/icons/hicolor/128x128/apps"

for dep in ffmpeg ffprobe; do
    command -v "$dep" >/dev/null || { echo "falta o $dep no PATH"; exit 1; }
done
command -v mediainfo >/dev/null || echo "aviso: sem mediainfo, arquivos ja prontos serao reconvertidos a toa"
python3 -c "import PyQt6" 2>/dev/null || { echo "falta o PyQt6 (pacman -S python-pyqt6)"; exit 1; }

mkdir -p "$BIN" "$APPS" "$ICONES" "$ICONES_PNG"
chmod +x "$PROJETO/carvideo_converter.py"
ln -sfn "$PROJETO/carvideo_converter.py" "$BIN/carvideo-converter"
cp -f "$PROJETO/carvideo-converter.svg" "$ICONES/carvideo-converter.svg"
# alguns lugares (bandeja, notificacoes) nao rasterizam SVG; o PNG cobre isso
[ -f "$PROJETO/logos/icone-128.png" ] && \
    cp -f "$PROJETO/logos/icone-128.png" "$ICONES_PNG/carvideo-converter.png"
sed "s|^Exec=carvideo-converter|Exec=$BIN/carvideo-converter|" \
    "$PROJETO/carvideo-converter.desktop" > "$APPS/carvideo-converter.desktop"

command -v update-desktop-database >/dev/null && update-desktop-database "$APPS" || true
command -v gtk-update-icon-cache >/dev/null && \
    gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" 2>/dev/null || true
# o KDE mantem um cache proprio do menu (ksycoca); sem reconstruir, o icone so
# aparece no proximo login
command -v kbuildsycoca6 >/dev/null && kbuildsycoca6 >/dev/null 2>&1 || true

echo "instalado:"
echo "  $BIN/carvideo-converter -> $PROJETO/carvideo_converter.py"
echo "  $APPS/carvideo-converter.desktop"
echo "  $ICONES/carvideo-converter.svg"
echo "  $ICONES_PNG/carvideo-converter.png"
echo
echo "Procure por 'CarVideo Converter' no menu. Para desinstalar: ./desinstalar.sh"
