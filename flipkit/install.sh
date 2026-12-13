#!/usr/bin/env bash
# Installationshilfe für FlipKit auf Arch Linux.
set -euo pipefail

echo ">> Systempakete installieren (pacman) ..."
sudo pacman -S --needed python python-pyserial python-pyqt6 python-pipx

echo ">> uFBT installieren (für das Kompilieren von .fap-Apps) ..."
if command -v pipx >/dev/null 2>&1; then
    pipx install ufbt || pipx upgrade ufbt || true
    pipx ensurepath || true
else
    pip install --user --upgrade --break-system-packages ufbt || true
fi

echo ">> Udev-Regel für Flipper-Zugriff ohne root (optional, empfohlen) ..."
RULE=/etc/udev/rules.d/42-flipper.rules
if [ ! -f "$RULE" ]; then
    echo 'SUBSYSTEMS=="usb", ATTRS{idVendor}=="0483", ATTRS{idProduct}=="5740", TAG+="uaccess"' \
        | sudo tee "$RULE" >/dev/null
    sudo udevadm control --reload-rules && sudo udevadm trigger || true
    echo "   Regel angelegt: $RULE"
else
    echo "   Regel existiert bereits: $RULE"
fi

echo ">> Eintrag im App-Menue anlegen ..."
DIR="$(cd "$(dirname "$0")" && pwd)"
chmod +x "$DIR/flipkit.py"
mkdir -p "$HOME/.local/share/applications"
cat > "$HOME/.local/share/applications/flipkit.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=FlipKit
Comment=Flipper Zero Toolkit – Dateien, BadUSB, Apps bauen
Exec=python3 "$DIR/flipkit.py"
Icon=input-gaming
Terminal=false
Categories=Utility;Development;
DESK
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true

echo
echo "Fertig. FlipKit findest du jetzt im App-Menue – oder starte mit:  ./flipkit.py"
echo "Falls der serielle Port verweigert wird, Nutzer zur Gruppe 'uucp' hinzufügen:"
echo "   sudo usermod -aG uucp \"$USER\"   (danach neu anmelden)"
