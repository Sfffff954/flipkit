#!/usr/bin/env bash
# Startet FlipKit. Legt beim ersten Lauf eine venv an und installiert Abhaengigkeiten.
set -e
cd "$(dirname "$0")"

if [ ! -d .venv ]; then
    echo "Erstelle virtuelle Umgebung (.venv) ..."
    python -m venv .venv
    ./.venv/bin/pip install --upgrade pip
    ./.venv/bin/pip install -r requirements.txt
fi

exec ./.venv/bin/python -m flipkit
