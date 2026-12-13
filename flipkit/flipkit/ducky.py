"""
DuckyScript-Werkzeuge für den BadUSB-Modus des Flipper Zero.

Enthält:
  * den Befehlssatz der Flipper-BadUSB-App (erweitertes DuckyScript 1.0)
  * eine Prüfung mit Fehlern/Hinweisen pro Zeile
  * einen Simulator ("Testlauf"), der zeigt, was getippt würde und wie lange es dauert
  * Snippets und eigene Vorlagen

Skripte sind reine Textdateien unter /ext/badusb/. Setze BadUSB nur auf Geräten
ein, für die du die Erlaubnis hast.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

BADUSB_DIR = "/ext/badusb"
LAYOUT_DIR = "/ext/badusb/assets/layouts"


def badusb_remote_path(filename: str) -> str:
    name = filename.strip().strip("/") or "payload.txt"
    if not name.lower().endswith(".txt"):
        name += ".txt"
    return BADUSB_DIR + "/" + name


# ---------------------------------------------------------------------- #
# Befehlssatz
# ---------------------------------------------------------------------- #
MODIFIERS = {"CTRL", "CONTROL", "SHIFT", "ALT", "GUI", "WINDOWS"}

SPECIAL_KEYS = {
    "ENTER", "ESC", "ESCAPE", "TAB", "SPACE", "BACKSPACE", "DELETE", "INSERT",
    "HOME", "END", "PAGEUP", "PAGEDOWN", "UP", "DOWN", "LEFT", "RIGHT",
    "UPARROW", "DOWNARROW", "LEFTARROW", "RIGHTARROW", "CAPSLOCK", "NUMLOCK",
    "SCROLLLOCK", "PRINTSCREEN", "BREAK", "PAUSE", "MENU", "APP",
} | {"F%d" % i for i in range(1, 13)}

MEDIA_KEYS = {
    "POWER", "REBOOT", "SLEEP", "LOGOFF", "EXIT", "HOME", "BACK", "FORWARD",
    "REFRESH", "SNAPSHOT", "PLAY", "PAUSE", "PLAY_PAUSE", "NEXT_TRACK",
    "PREV_TRACK", "STOP", "EJECT", "MUTE", "VOLUME_UP", "VOLUME_DOWN", "FN",
    "BRIGHT_UP", "BRIGHT_DOWN",
}

NUMBER_CMDS = {"DELAY", "DEFAULT_DELAY", "DEFAULTDELAY", "STRING_DELAY", "STRINGDELAY",
               "DEFAULT_STRING_DELAY", "DEFAULTSTRINGDELAY", "REPEAT", "ALTCHAR"}
TEXT_CMDS = {"STRING", "STRINGLN", "ALTSTRING", "ALTCODE"}
NOARG_CMDS = {"WAIT_FOR_BUTTON_PRESS", "LEFTCLICK", "LEFT_CLICK", "RIGHTCLICK", "RIGHT_CLICK"}
OTHER_CMDS = {"REM", "HOLD", "RELEASE", "SYSRQ", "ID", "BLE_ID", "BT_ID", "MEDIA",
              "GLOBE", "MOUSEMOVE", "MOUSE_MOVE", "MOUSESCROLL", "MOUSE_SCROLL"}

ALL_COMMANDS = sorted(NUMBER_CMDS | TEXT_CMDS | NOARG_CMDS | OTHER_CMDS | MODIFIERS
                      | SPECIAL_KEYS | {"CTRL-ALT", "CTRL-SHIFT", "ALT-SHIFT", "GUI-SHIFT",
                                        "ALT-GUI", "GUI-CTRL"})

# Befehle, die ein Argument brauchen (Autovervollständigung hängt ein Leerzeichen an)
NEEDS_ARG = NUMBER_CMDS | TEXT_CMDS | OTHER_CMDS | MODIFIERS | {
    "CTRL-ALT", "CTRL-SHIFT", "ALT-SHIFT", "GUI-SHIFT", "ALT-GUI", "GUI-CTRL"}

# Für die Palette: Gruppe -> [(einzufügender Text, Beschreibung)]
COMMAND_GROUPS: Dict[str, List[Tuple[str, str]]] = {
    "Grundlagen": [
        ("REM ", "Kommentar – wird ignoriert"),
        ("STRING ", "Tippt den Text"),
        ("STRINGLN ", "Tippt den Text und drückt Enter"),
        ("DELAY ", "Pause in Millisekunden, z. B. DELAY 500"),
        ("DEFAULT_DELAY ", "Pause vor jedem folgenden Befehl"),
        ("STRING_DELAY ", "Tippgeschwindigkeit nur für den nächsten STRING (ms/Taste)"),
        ("DEFAULT_STRING_DELAY ", "Tippgeschwindigkeit für alle STRINGs (ms/Taste)"),
        ("REPEAT ", "Wiederholt die vorige Zeile n-mal"),
        ("WAIT_FOR_BUTTON_PRESS", "Wartet, bis du am Flipper eine Taste drückst"),
    ],
    "Tastenkombis": [
        ("GUI ", "Windows-/Super-/Cmd-Taste + Taste, z. B. GUI r"),
        ("CTRL ", "Strg + Taste, z. B. CTRL c"),
        ("ALT ", "Alt + Taste, z. B. ALT F4"),
        ("SHIFT ", "Umschalt + Taste"),
        ("CTRL-ALT ", "Strg+Alt + Taste, z. B. CTRL-ALT t"),
        ("CTRL-SHIFT ", "Strg+Umschalt + Taste"),
        ("ALT-SHIFT ", "Alt+Umschalt + Taste"),
        ("GUI-SHIFT ", "Win+Umschalt + Taste"),
    ],
    "Tasten": [
        ("ENTER", "Eingabe"), ("ESC", "Escape"), ("TAB", "Tabulator"), ("SPACE", "Leertaste"),
        ("BACKSPACE", "Rücktaste"), ("DELETE", "Entf"), ("INSERT", "Einfg"),
        ("UP", "Pfeil hoch"), ("DOWN", "Pfeil runter"), ("LEFT", "Pfeil links"),
        ("RIGHT", "Pfeil rechts"), ("HOME", "Pos1"), ("END", "Ende"),
        ("PAGEUP", "Bild hoch"), ("PAGEDOWN", "Bild runter"), ("CAPSLOCK", "Feststelltaste"),
        ("NUMLOCK", "Num-Taste"), ("SCROLLLOCK", "Rollen"), ("PRINTSCREEN", "Druck"),
        ("PAUSE", "Pause/Untbr"), ("MENU", "Kontextmenü-Taste"),
    ],
    "Funktionstasten": [("F%d" % i, "F%d" % i) for i in range(1, 13)],
    "Halten & Loslassen": [
        ("HOLD ", "Taste gedrückt halten (bis RELEASE), max. 5 gleichzeitig"),
        ("RELEASE ", "Gehaltene Taste loslassen"),
    ],
    "Sonderzeichen": [
        ("ALTSTRING ", "Text per Alt+Numpad tippen – unabhängig vom Tastaturlayout"),
        ("ALTCHAR ", "Ein Zeichen per Alt+Numpad-Code, z. B. ALTCHAR 64"),
        ("SYSRQ ", "SysRq-Befehl (Linux)"),
    ],
    "Medien": [
        ("MEDIA VOLUME_UP", "Lauter"), ("MEDIA VOLUME_DOWN", "Leiser"), ("MEDIA MUTE", "Stumm"),
        ("MEDIA PLAY_PAUSE", "Play/Pause"), ("MEDIA NEXT_TRACK", "Nächster Titel"),
        ("MEDIA PREV_TRACK", "Vorheriger Titel"),
        ("MEDIA BRIGHT_UP", "Heller"), ("MEDIA BRIGHT_DOWN", "Dunkler"),
    ],
    "Maus": [
        ("LEFTCLICK", "Linksklick"), ("RIGHTCLICK", "Rechtsklick"),
        ("MOUSEMOVE ", "Maus bewegen: MOUSEMOVE x y"),
        ("MOUSESCROLL ", "Scrollen: MOUSESCROLL n"),
    ],
    "Gerät": [
        ("ID ", "Eigene USB-ID (nur 1. Zeile): ID 1234:abcd Hersteller:Produkt"),
        ("BLE_ID ", "Bluetooth-Modus (nur 1. Zeile): BLE_ID AA:BB:CC:DD:EE:FF Name"),
    ],
}

def completion_words() -> List[str]:
    """Befehle für die Autovervollständigung – gängige zuerst."""
    words: List[str] = []
    for cmds in COMMAND_GROUPS.values():
        for text, _ in cmds:
            w = text.strip().split(" ", 1)[0]
            if w not in words:
                words.append(w)
    words += [c for c in ALL_COMMANDS if c not in words]
    return words


# Fertige Bausteine (harmlose Alltagsaktionen)
SNIPPETS: Dict[str, str] = {
    "Warten, bis der PC das Keyboard erkennt": "DELAY 1500\n",
    "Ausführen-Dialog öffnen (Windows)": "GUI r\nDELAY 500\n",
    "Programm über Ausführen starten (Windows)": "GUI r\nDELAY 500\nSTRING notepad\nENTER\nDELAY 1000\n",
    "Terminal öffnen (Linux, GNOME/KDE)": "CTRL-ALT t\nDELAY 1000\n",
    "Spotlight-Suche (macOS)": "GUI SPACE\nDELAY 500\n",
    "Alles markieren & kopieren": "CTRL a\nCTRL c\n",
    "Fenster schließen (Windows/Linux)": "ALT F4\n",
    "Desktop anzeigen (Windows)": "GUI d\n",
    "Bildschirm sperren (Windows)": "GUI l\n",
    "Langsam tippen (für träge PCs)": "DEFAULT_STRING_DELAY 30\n",
}

TEMPLATES: Dict[str, str] = {
    "Leer": "REM Neues BadUSB-Skript\n",
    "Hallo Welt (Editor, Windows)": (
        "REM Oeffnet den Editor und schreibt eine Zeile.\n"
        "DELAY 1000\n"
        "GUI r\n"
        "DELAY 500\n"
        "STRING notepad\n"
        "ENTER\n"
        "DELAY 1000\n"
        "STRINGLN Hallo vom Flipper Zero!\n"
    ),
    "Hallo Welt (Terminal, Linux)": (
        "REM Oeffnet ein Terminal und gibt eine Zeile aus.\n"
        "DELAY 1000\n"
        "CTRL-ALT t\n"
        "DELAY 1000\n"
        "STRINGLN echo Hallo vom Flipper\n"
    ),
    "Kommentierte Vorlage": (
        "REM ===== Kopf =====\n"
        "REM Titel: \n"
        "REM Ziel-OS: \n"
        "REM Beschreibung: \n"
        "DEFAULT_DELAY 50\n"
        "DELAY 1500\n"
        "REM ===== Aktionen =====\n"
        "STRING Hier deinen Text\n"
        "ENTER\n"
    ),
    "Medien-Fernbedienung": (
        "REM Lautstaerke hoch und Musik pausieren\n"
        "DELAY 1000\n"
        "MEDIA VOLUME_UP\n"
        "REPEAT 4\n"
        "MEDIA PLAY_PAUSE\n"
    ),
}

# Anzeigenamen für den Simulator
_NICE = {"GUI": "Win", "WINDOWS": "Win", "CTRL": "Strg", "CONTROL": "Strg", "ALT": "Alt",
         "SHIFT": "Umschalt", "ENTER": "Enter", "ESC": "Esc", "ESCAPE": "Esc", "TAB": "Tab",
         "SPACE": "Leertaste", "BACKSPACE": "Rücktaste", "DELETE": "Entf", "UP": "↑",
         "DOWN": "↓", "LEFT": "←", "RIGHT": "→", "UPARROW": "↑", "DOWNARROW": "↓",
         "LEFTARROW": "←", "RIGHTARROW": "→"}


def _nice(tok: str) -> str:
    return _NICE.get(tok.upper(), tok.upper() if len(tok) == 1 else tok.title())


# ---------------------------------------------------------------------- #
# Prüfung
# ---------------------------------------------------------------------- #
@dataclass
class Issue:
    line: int      # 1-basiert
    level: str     # "error" | "warn"
    message: str


def _split_combo(line: str) -> Optional[Tuple[List[str], List[str]]]:
    """Zerlegt 'CTRL-ALT t' / 'CTRL ALT DELETE' in (modifier, rest) – oder None."""
    tokens = [t for t in re.split(r"[ \-]+", line.strip()) if t]
    mods: List[str] = []
    for t in tokens:
        if t.upper() in MODIFIERS:
            mods.append(t.upper())
        else:
            break
    if not mods:
        return None
    return mods, tokens[len(mods):]


def _is_key(tok: str) -> bool:
    return tok.upper() in SPECIAL_KEYS or len(tok) == 1


def _is_int(s: str) -> bool:
    return bool(re.fullmatch(r"\d+", s.strip()))


def check(script: str) -> List[Issue]:
    """Prüft ein Skript und liefert Fehler und Hinweise pro Zeile."""
    issues: List[Issue] = []
    held: List[str] = []
    prev_cmd_line: Optional[int] = None
    first_code_line = True
    for no, raw in enumerate(script.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        head, _, arg = line.partition(" ")
        cmd = head.upper()
        arg = arg.strip()

        if cmd == "REM":
            continue

        if cmd in ("ID", "BLE_ID", "BT_ID"):
            if not first_code_line:
                issues.append(Issue(no, "error", "%s muss in der ersten Zeile stehen" % cmd))
            if cmd == "ID" and not re.match(r"^[0-9a-fA-F]{1,4}:[0-9a-fA-F]{1,4}\b", arg):
                issues.append(Issue(no, "error", "ID erwartet VID:PID in Hex, z. B. ID 046d:c31c"))
            if cmd != "ID" and len(arg.split(" ", 1)) < 2:
                issues.append(Issue(no, "error", "%s erwartet MAC-Adresse und Namen" % cmd))
        first_code_line = False

        if cmd in NUMBER_CMDS:
            if not arg:
                issues.append(Issue(no, "error", "%s braucht eine Zahl" % cmd))
            elif not _is_int(arg):
                issues.append(Issue(no, "error", "%s erwartet eine ganze Zahl, nicht „%s“" % (cmd, arg)))
            elif cmd == "REPEAT" and prev_cmd_line is None:
                issues.append(Issue(no, "error", "REPEAT ohne vorherigen Befehl"))
            elif cmd in ("DELAY",) and int(arg) > 60000:
                issues.append(Issue(no, "warn", "Sehr lange Pause (%d s)" % (int(arg) // 1000)))
        elif cmd in TEXT_CMDS:
            if not arg and cmd != "STRINGLN":
                issues.append(Issue(no, "warn", "%s ohne Text" % cmd))
            if cmd in ("STRING", "STRINGLN") and re.search(r"[^\x00-\x7f]", arg):
                bad = "".join(sorted(set(re.findall(r"[^\x00-\x7f]", arg))))
                issues.append(Issue(no, "warn",
                                    "Zeichen „%s“ klappen evtl. nicht mit jedem Layout – ggf. ALTSTRING nutzen" % bad))
        elif cmd in NOARG_CMDS:
            if arg:
                issues.append(Issue(no, "warn", "%s erwartet keine Parameter" % cmd))
        elif cmd in ("HOLD", "RELEASE"):
            if not arg:
                issues.append(Issue(no, "error", "%s braucht eine Taste" % cmd))
            elif not (_is_key(arg) or arg.upper() in MODIFIERS or arg.upper() in ("LEFTCLICK", "RIGHTCLICK")):
                issues.append(Issue(no, "error", "Unbekannte Taste „%s“" % arg))
            elif cmd == "HOLD":
                held.append(arg.upper())
                if len(held) > 5:
                    issues.append(Issue(no, "error", "Maximal 5 Tasten gleichzeitig halten"))
            else:
                if arg.upper() in held:
                    held.remove(arg.upper())
                else:
                    issues.append(Issue(no, "warn", "RELEASE ohne vorheriges HOLD %s" % arg))
        elif cmd == "MEDIA":
            if arg.upper() not in MEDIA_KEYS:
                issues.append(Issue(no, "error", "Unbekannte Medientaste „%s“" % arg))
        elif cmd in ("MOUSEMOVE", "MOUSE_MOVE"):
            if not re.fullmatch(r"-?\d+\s+-?\d+", arg):
                issues.append(Issue(no, "error", "MOUSEMOVE erwartet zwei Zahlen: x y"))
        elif cmd in ("MOUSESCROLL", "MOUSE_SCROLL"):
            if not re.fullmatch(r"-?\d+", arg):
                issues.append(Issue(no, "error", "MOUSESCROLL erwartet eine Zahl"))
        elif cmd in ("SYSRQ", "GLOBE"):
            if not arg:
                issues.append(Issue(no, "error", "%s braucht eine Taste" % cmd))
        elif cmd in ("ID", "BLE_ID", "BT_ID"):
            pass
        elif cmd in SPECIAL_KEYS:
            if arg:
                issues.append(Issue(no, "warn", "Text nach %s wird ignoriert" % cmd))
        else:
            combo = _split_combo(line)
            if combo is not None:
                _mods, rest = combo
                if len(rest) > 1:
                    issues.append(Issue(no, "error", "Nach den Modifiern ist nur eine Taste erlaubt"))
                elif rest and not _is_key(rest[0]):
                    issues.append(Issue(no, "error", "Unbekannte Taste „%s“" % rest[0]))
            else:
                hint = ""
                close = [c for c in ALL_COMMANDS if c.startswith(cmd[:3])] if len(cmd) >= 3 else []
                if close:
                    hint = " – meintest du %s?" % close[0]
                issues.append(Issue(no, "error", "Unbekannter Befehl „%s“%s" % (head, hint)))
        prev_cmd_line = no
    for k in held:
        issues.append(Issue(len(script.splitlines()) or 1, "warn", "%s wird am Ende noch gehalten" % k))
    return issues


def validate(script: str) -> List[str]:
    """Kompatibilität: Liste von Texten 'Zeile n: ...'."""
    return ["Zeile %d: %s" % (i.line, i.message) for i in check(script)]


# ---------------------------------------------------------------------- #
# Simulator
# ---------------------------------------------------------------------- #
@dataclass
class Step:
    line: int          # 1-basiert
    kind: str          # "wait" | "type" | "key" | "info"
    label: str         # Beschreibung
    ms: int            # Dauer in ms
    typed: str = ""    # Text für die Vorschau
    key: str = ""      # Tastenkürzel für die Vorschau


TYPE_MS_PER_CHAR = 6  # grobe Schätzung ohne STRING_DELAY


def simulate(script: str) -> List[Step]:
    """Übersetzt ein Skript in nachvollziehbare Schritte (ohne etwas auszuführen)."""
    steps: List[Step] = []
    default_delay = 0
    default_sdelay = 0
    once_sdelay: Optional[int] = None
    last: List[Step] = []

    def add(new: List[Step]) -> None:
        nonlocal last
        for s in new:
            if default_delay and s.kind != "wait":
                steps.append(Step(s.line, "wait", "Standardpause %d ms" % default_delay, default_delay))
            steps.append(s)
        last = new

    for no, raw in enumerate(script.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        head, _, arg = line.partition(" ")
        cmd = head.upper()
        arg_s = arg.strip()
        if cmd == "REM":
            continue
        if cmd == "DELAY" and _is_int(arg_s):
            add([Step(no, "wait", "Warte %d ms" % int(arg_s), int(arg_s))])
        elif cmd in ("DEFAULT_DELAY", "DEFAULTDELAY") and _is_int(arg_s):
            default_delay = int(arg_s)
            steps.append(Step(no, "info", "Standardpause = %d ms" % default_delay, 0))
        elif cmd in ("STRING_DELAY", "STRINGDELAY") and _is_int(arg_s):
            once_sdelay = int(arg_s)
            steps.append(Step(no, "info", "Nächster Text: %d ms pro Taste" % once_sdelay, 0))
        elif cmd in ("DEFAULT_STRING_DELAY", "DEFAULTSTRINGDELAY") and _is_int(arg_s):
            default_sdelay = int(arg_s)
            steps.append(Step(no, "info", "Tippgeschwindigkeit = %d ms pro Taste" % default_sdelay, 0))
        elif cmd in ("STRING", "STRINGLN", "ALTSTRING", "ALTCODE"):
            text = arg  # Leerzeichen am Anfang erhalten
            per = once_sdelay if once_sdelay is not None else (default_sdelay or TYPE_MS_PER_CHAR)
            if cmd in ("ALTSTRING", "ALTCODE"):
                per = max(per, 4 * TYPE_MS_PER_CHAR)
            once_sdelay = None
            typed = text + ("\n" if cmd == "STRINGLN" else "")
            label = "Tippt „%s“%s" % (text if len(text) < 60 else text[:57] + "…",
                                       " + Enter" if cmd == "STRINGLN" else "")
            add([Step(no, "type", label, per * len(typed), typed=typed)])
        elif cmd == "REPEAT" and _is_int(arg_s):
            rep = []
            for _ in range(int(arg_s)):
                rep += [Step(no, s.kind, s.label + " (Wdh.)", s.ms, s.typed, s.key) for s in last]
            add(rep)
            last = last  # REPEAT wiederholt den Original-Befehl
        elif cmd == "WAIT_FOR_BUTTON_PRESS":
            add([Step(no, "info", "Wartet auf Tastendruck am Flipper", 0)])
        elif cmd in ("HOLD", "RELEASE"):
            add([Step(no, "key", "%s %s" % ("Halte" if cmd == "HOLD" else "Lasse los:", _nice(arg_s)), 5)])
        elif cmd == "MEDIA":
            add([Step(no, "key", "Medientaste %s" % arg_s, 5, key="♪ " + arg_s.title())])
        elif cmd in ("LEFTCLICK", "LEFT_CLICK", "RIGHTCLICK", "RIGHT_CLICK", "MOUSEMOVE",
                     "MOUSE_MOVE", "MOUSESCROLL", "MOUSE_SCROLL"):
            add([Step(no, "key", "Maus: %s" % line, 5)])
        elif cmd in ("ID", "BLE_ID", "BT_ID"):
            steps.append(Step(no, "info", "Gerätekennung: %s" % arg_s, 0))
        elif cmd in ("SYSRQ", "ALTCHAR", "GLOBE"):
            add([Step(no, "key", line, 10, key=line)])
        else:
            combo = _split_combo(line)
            if combo is not None:
                mods, rest = combo
                keys = [_nice(m) for m in mods] + [_nice(r) for r in rest]
                k = "+".join(keys)
                add([Step(no, "key", "Drückt %s" % k, 10, key=k)])
            elif cmd in SPECIAL_KEYS:
                typed = {"ENTER": "\n", "TAB": "\t", "SPACE": " "}.get(cmd, "")
                if cmd == "BACKSPACE":
                    add([Step(no, "key", "Drückt Rücktaste", 5, key="⌫")])
                else:
                    add([Step(no, "key", "Drückt %s" % _nice(cmd), 5, typed=typed,
                              key="" if typed else _nice(cmd))])
            else:
                steps.append(Step(no, "info", "⚠ Unbekannt: %s" % line, 0))
    return steps


def total_ms(steps: List[Step]) -> int:
    return sum(s.ms for s in steps)


# ---------------------------------------------------------------------- #
# Eigene Vorlagen
# ---------------------------------------------------------------------- #
def user_template_dir() -> str:
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    d = os.path.join(base, "flipkit", "templates")
    os.makedirs(d, exist_ok=True)
    return d


def list_user_templates() -> Dict[str, str]:
    d = user_template_dir()
    out: Dict[str, str] = {}
    for f in sorted(os.listdir(d)):
        if f.endswith(".txt"):
            with open(os.path.join(d, f), encoding="utf-8", errors="replace") as fh:
                out[f[:-4]] = fh.read()
    return out


def _safe(name: str) -> str:
    return re.sub(r"[^\w\- ]", "_", name).strip() or "vorlage"


def save_user_template(name: str, text: str) -> str:
    path = os.path.join(user_template_dir(), _safe(name) + ".txt")
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return path


def delete_user_template(name: str) -> None:
    path = os.path.join(user_template_dir(), _safe(name) + ".txt")
    if os.path.exists(path):
        os.remove(path)
