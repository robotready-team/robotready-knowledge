#!/usr/bin/env bash
# Avvia la GUI con il Python del virtualenv, come root (serve per la porta 80 dei webhook).
# -E mantiene DISPLAY/XAUTHORITY per aprire la finestra; su Wayland può servire: xhost +si:localuser:root
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR" || exit 1
exec sudo -E "$DIR/.venv/bin/python" gui.py "$@"
