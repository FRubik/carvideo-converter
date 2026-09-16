#!/usr/bin/env bash
# Remove o que o instalar.sh criou. O projeto em si nao e' tocado.
set -euo pipefail
rm -fv "$HOME/.local/bin/carvideo-converter" \
       "$HOME/.local/share/applications/carvideo-converter.desktop" \
       "$HOME/.local/share/icons/hicolor/scalable/apps/carvideo-converter.svg" \
       "$HOME/.local/share/icons/hicolor/128x128/apps/carvideo-converter.png"
command -v update-desktop-database >/dev/null && \
    update-desktop-database "$HOME/.local/share/applications" || true
command -v gtk-update-icon-cache >/dev/null && \
    gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" 2>/dev/null || true
command -v kbuildsycoca6 >/dev/null && kbuildsycoca6 >/dev/null 2>&1 || true
echo "removido. o projeto continua em $(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
