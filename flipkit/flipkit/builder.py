"""
Wrapper um uFBT (micro Flipper Build Tool) zum Kompilieren von .fap-Apps.

uFBT ist das offizielle, schlanke Build-Tool für Flipper-Zero-Apps. Es lädt beim
ersten Lauf das SDK herunter und baut aus einer application.fam ein .fap-Paket.
Installation (nicht Teil der Firmware): per pipx oder pip.

Dieses Modul startet uFBT als Unterprozess und streamt dessen Ausgabe zeilenweise
an einen Callback, damit die GUI live mitloggen kann.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from typing import Callable, List, Optional

OutputCb = Callable[[str], None]


def is_app_dir(path: str) -> bool:
    """True, wenn der Ordner eine Flipper-App-Beschreibung (application.fam) hat."""
    return os.path.isfile(os.path.join(path, "application.fam"))


def find_faps(app_dir: str) -> List[str]:
    """Findet gebaute .fap-Dateien (zuerst in dist/, dann im Ordner selbst)."""
    results: List[str] = []
    seen = set()
    for base in (os.path.join(app_dir, "dist"), app_dir):
        if not os.path.isdir(base):
            continue
        for root, _dirs, files in os.walk(base):
            for f in files:
                if f.endswith(".fap"):
                    rp = os.path.realpath(os.path.join(root, f))
                    if rp not in seen:
                        seen.add(rp)
                        results.append(os.path.join(root, f))
    return results


def _env_with_local_bin() -> dict:
    """PATH um ~/.local/bin ergänzen, damit per 'pip --user' installierte Tools
    (ufbt) und deren Unterbefehle gefunden werden."""
    env = os.environ.copy()
    local_bin = os.path.expanduser("~/.local/bin")
    path = env.get("PATH", "")
    if local_bin not in path.split(os.pathsep):
        env["PATH"] = local_bin + os.pathsep + path
    return env


def ufbt_command() -> List[str]:
    """Ermittelt, wie uFBT aufzurufen ist."""
    exe = shutil.which("ufbt")
    if exe:
        return [exe]
    local = os.path.expanduser("~/.local/bin/ufbt")
    if os.path.isfile(local):
        return [local]
    # Fallback: als Python-Modul (funktioniert mit aktuellen ufbt-Versionen).
    return [sys.executable, "-m", "ufbt"]


def ufbt_available() -> bool:
    exe = shutil.which("ufbt") or (
        os.path.expanduser("~/.local/bin/ufbt")
        if os.path.isfile(os.path.expanduser("~/.local/bin/ufbt"))
        else None
    )
    if exe:
        return True
    # Modul-Variante prüfen.
    try:
        import importlib.util

        return importlib.util.find_spec("ufbt") is not None
    except Exception:
        return False


def _stream(cmd: List[str], cwd: Optional[str], on_output: OutputCb) -> int:
    on_output("$ " + " ".join(cmd))
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            env=_env_with_local_bin(),
        )
    except FileNotFoundError as exc:
        on_output("Fehler: Befehl nicht gefunden (%s)" % exc)
        return 127
    assert proc.stdout is not None
    for line in proc.stdout:
        on_output(line.rstrip("\n"))
    proc.wait()
    on_output("[Beendet mit Code %d]" % proc.returncode)
    return proc.returncode


def run_ufbt(args: List[str], cwd: Optional[str], on_output: OutputCb) -> int:
    """Startet uFBT mit den gegebenen Argumenten im Verzeichnis cwd."""
    return _stream(ufbt_command() + args, cwd, on_output)


# --- Komfortfunktionen -------------------------------------------------- #
def build(app_dir: str, on_output: OutputCb) -> int:
    """Baut die App im Verzeichnis (erwartet dort eine application.fam)."""
    return run_ufbt(["build"], app_dir, on_output)


def launch(app_dir: str, on_output: OutputCb) -> int:
    """Baut die App und startet sie über USB auf dem angeschlossenen Flipper.
    Wichtig: qFlipper / lab.flipper.net dürfen dabei nicht verbunden sein."""
    return run_ufbt(["launch"], app_dir, on_output)


def update_sdk(on_output: OutputCb, channel: str = "release") -> int:
    """Lädt/aktualisiert das Flipper-SDK (einmalig nötig, braucht Internet)."""
    return run_ufbt(["update", "--channel=%s" % channel], None, on_output)


def create_app(parent_dir: str, app_id: str, on_output: OutputCb) -> int:
    """Legt in parent_dir ein App-Grundgerüst mit der ID app_id an."""
    return run_ufbt(["create", "APPID=%s" % app_id], parent_dir, on_output)


def install_ufbt(on_output: OutputCb) -> int:
    """Installiert uFBT. Bevorzugt pipx, sonst pip --user (mit Arch-Fallback)."""
    pipx = shutil.which("pipx")
    if pipx:
        rc = _stream([pipx, "install", "ufbt"], None, on_output)
        if rc == 0:
            return rc
        on_output("pipx-Installation fehlgeschlagen, versuche pip ...")
    # pip --user; --break-system-packages für Arch (PEP 668).
    rc = _stream(
        [sys.executable, "-m", "pip", "install", "--user", "--upgrade", "ufbt"],
        None,
        on_output,
    )
    if rc != 0:
        on_output("Versuche erneut mit --break-system-packages (Arch/PEP 668) ...")
        rc = _stream(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--user",
                "--upgrade",
                "--break-system-packages",
                "ufbt",
            ],
            None,
            on_output,
        )
    return rc
