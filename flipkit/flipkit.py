#!/usr/bin/env python3
"""Start-Skript für FlipKit (ohne Installation).

    ./flipkit.py

Prüft, ob PyQt6 und pyserial vorhanden sind, und startet sonst mit einem
verständlichen Hinweis für Arch Linux.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def _check_deps() -> None:
    missing = []
    try:
        import PyQt6  # noqa: F401
    except ImportError:
        missing.append("PyQt6  (Arch: sudo pacman -S python-pyqt6)")
    try:
        import serial  # noqa: F401
        import serial.tools.list_ports  # noqa: F401
    except ImportError:
        missing.append("pyserial  (Arch: sudo pacman -S python-pyserial)")
    if missing:
        sys.stderr.write(
            "Fehlende Abhängigkeiten:\n  - " + "\n  - ".join(missing) + "\n\n"
            "Siehe README.md oder führe ./install.sh aus.\n"
        )
        raise SystemExit(1)


def main() -> int:
    _check_deps()
    from flipkit.gui import main as gui_main

    return gui_main()


if __name__ == "__main__":
    raise SystemExit(main())
