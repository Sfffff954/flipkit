# FlipKit 3

Ein modernes GUI-Toolkit für den **Flipper Zero** auf Linux (getestet für Arch).
Es bündelt drei Dinge in einer Oberfläche:

1. **Dateien hochladen** – beliebige Dateien per USB auf den Flipper schieben
   (z. B. `.sub`, `.nfc`, `.ir`, `.fap`, Musik …).
2. **BadUSB / DuckyScript** – ein Editor mit Befehlsreferenz und Vorlagen,
   der Skripte direkt nach `/ext/badusb/` hochlädt.
3. **Kompilieren** – `.fap`-Apps mit **uFBT** bauen und per USB starten.

Die Kommunikation läuft über die serielle CLI des Flipper
(`storage write_chunk`, binär-sicher) – dieselbe Methode wie bei den offiziellen
Flipper-Skripten.

---

## Installation (Arch Linux)

Schnellweg:

```bash
chmod +x install.sh flipkit.py
./install.sh
```

Oder manuell:

```bash
# Systempakete
sudo pacman -S --needed python python-pyserial python-pyqt6 python-pipx

# uFBT (nur fürs Kompilieren nötig)
pipx install ufbt
```

> **Hinweis zu pip auf Arch:** Arch verwaltet Python-Pakete über pacman
> (PEP 668). Deshalb `pacman` bzw. `pipx` statt `pip` benutzen. Falls du doch
> `pip` nimmst, brauchst du `--break-system-packages`.

### Start

```bash
./flipkit.py
```

oder

```bash
python -m flipkit
```

**Alternative ohne Systempakete** (eigene virtuelle Umgebung, installiert sich
beim ersten Lauf selbst):

```bash
./run.sh
```

---

## Zugriff auf den seriellen Port

Standardmäßig taucht der Flipper als `/dev/ttyACM0` auf. Wenn der Zugriff
verweigert wird:

- Udev-Regel setzen (macht `install.sh` automatisch), **oder**
- deinen Benutzer zur Gruppe `uucp` hinzufügen (auf Arch die Gruppe für serielle
  Ports):

  ```bash
  sudo usermod -aG uucp "$USER"
  # danach ab- und wieder anmelden
  ```

Schließe **qFlipper** und die Web-CLI (lab.flipper.net), während FlipKit
verbunden ist – es kann immer nur ein Programm den Port nutzen.

---

## Funktionen

**Verbindung**
- Automatische Verbindung beim Einstecken, Abziehen wird erkannt
- Geräteinfo und freier Platz auf der SD-Karte auf der Startseite

**Dateien**
- Drag & Drop von Dateien oder ganzen Ordnern zum Hochladen
- Dateibrowser direkt auf dem Flipper: Ordner öffnen, anlegen, löschen
- **Herunterladen** von Dateien und ganzen Ordnern (Struktur bleibt erhalten)

**Live-Bildschirm** (neu)
- Flipper-Bildschirm in Echtzeit, groß in orangener LCD-Optik
- Steuerkreuz per Maus oder Tastatur (Pfeile/WASD, Enter = OK, Rücktaste/Esc = Zurück),
  lang gedrückt = langer Tastendruck
- Screenshots speichern (4-fach vergrößert) oder in die Zwischenablage
- Startet automatisch beim Öffnen der Seite und stoppt beim Verlassen

**Backup** (neu)
- Ausgewählte Ordner der SD-Karte als ZIP sichern (mit Info-Datei: Gerät, Datum, Firmware)
- Backup per Klick zurückspielen

**BadUSB-Editor** (stark verbessert)
- Zeilennummern, Syntax-Highlighting, aktuelle Zeile hervorgehoben
- **Autovervollständigung** ab 2 Buchstaben oder mit `Strg+Leertaste` (gängige Befehle zuerst)
- **Prüfung pro Zeile**: falsche Befehle (mit Vorschlag, z. B. „meintest du STRING?“),
  fehlende/falsche Zahlen, unbekannte Tasten und Medientasten, ID nicht in Zeile 1,
  HOLD ohne RELEASE, Umlaute mit Hinweis auf ALTSTRING. Klick auf einen Fehler springt zur Zeile.
- **Testlauf** (`F5`): zeigt Schritt für Schritt, was getippt würde, mit Vorschau „am Zielrechner“,
  geschätzter Laufzeit und markierter aktueller Zeile – ohne etwas auszuführen
- Vollständiger Befehlssatz der Flipper-BadUSB-App inkl. HOLD/RELEASE, STRING_DELAY,
  ALTSTRING, MEDIA-Tasten, Maus und USB-/Bluetooth-ID; Suche versteht deutsche Begriffe
- **Bausteine** für häufige Aufgaben (Ausführen-Dialog, Terminal, Spotlight …)
- **Eigene Vorlagen** speichern und löschen (liegen unter `~/.local/share/flipkit/templates`)
- Skripte **vom Flipper öffnen**, bearbeiten und zurückladen
- Prüft, welche **Tastaturlayouts** auf dem Flipper liegen, und erklärt, wo man sie einstellt
- Warnung, wenn ein Skript mit Fehlern hochgeladen werden soll; Entwurf wird automatisch gespeichert

**Apps bauen** mit uFBT in drei Schritten, eigene Build-Konsole.

**Tastenkürzel:** `Strg+1…7` Seiten · `Strg+S` Skript speichern · `Strg+U` hochladen ·
`F5` Testlauf · `Entf` Datei aus der Liste entfernen

> Hinweis: Während der Live-Bildschirm läuft, nutzt er die Verbindung exklusiv.
> Andere Aktionen sind dann gesperrt – einfach die Seite wechseln, dann stoppt er.

## Bedienung (Details)

### Verbinden
Oben den Port wählen (Flipper-Ports stehen zuerst) und **Verbinden**. Nach dem
Verbinden erscheinen ein paar Geräteinfos im Protokoll.

### Dateien
- **Dateien hinzufügen** → eine oder mehrere lokale Dateien wählen.
- **Verzeichnis** auf dem Flipper setzen (Schnellbuttons für `apps`, `subghz`,
  `nfc`, `infrared`, `badusb`, `music_player`).
- **Hochladen**. Nicht vorhandene Zielordner werden automatisch angelegt.
- **Zielverzeichnis auflisten** zeigt den Inhalt im Protokoll.

### BadUSB / DuckyScript
- Links der Editor, rechts Buttons, die Befehle an der Cursorposition einfügen.
- **Vorlage** laden (z. B. „Hallo Welt“) als Startpunkt.
- **Prüfen** macht eine einfache Plausibilitätsprüfung.
- **Lokal speichern** oder **Auf Flipper hochladen** (landet unter
  `/ext/badusb/<name>.txt`).

> Für andere Tastaturlayouts (z. B. Deutsch) im Flipper unter
> *Bad USB → ... → Keyboard Layout* die passende `.kl`-Datei wählen.

### Kompilieren (uFBT)
- **uFBT installieren** (falls noch nicht da) und **SDK laden/aktualisieren**
  (einmalig, braucht Internet).
- **App-Verzeichnis** wählen (muss eine `application.fam` enthalten) oder mit
  **Grundgerüst erzeugen** eine neue App anlegen.
- **Bauen** erzeugt die `.fap` (liegt danach im `dist/`-Ordner der App).
- **Bauen & auf Flipper starten** lädt sie zusätzlich per USB und startet sie.

---

## Projektstruktur

```
flipkit/
  flipper.py   # serielle CLI: Upload/Download, Ordner, Live-Bildschirm (RPC)
  ducky.py     # DuckyScript: Befehle, Prüfung, Testlauf, Vorlagen
  widgets.py   # Editor, Bildschirmanzeige, Stil
  builder.py   # uFBT-Wrapper (build/launch/create/update/install)
  gui.py       # PyQt6-Oberfläche
flipkit.py     # Start-Skript
install.sh     # Arch-Installationshilfe
```

Die Module `flipper`, `ducky` und `builder` haben **keine GUI-Abhängigkeit** und
lassen sich auch einzeln in eigenen Skripten verwenden, z. B.:

```python
from flipkit.flipper import FlipperStorage

with FlipperStorage("/dev/ttyACM0") as f:
    f.send_file("bild.fap", "/ext/apps/Tools/bild.fap")
    print(f.list_dir("/ext/apps/Tools"))
```

---

## Rechtlicher Hinweis

Der Flipper Zero und BadUSB sind legitime Werkzeuge für Sicherheitstests,
Automatisierung und Basteln. Setze sie **nur auf eigenen Geräten oder mit
ausdrücklicher Erlaubnis** ein. Du bist für die Nutzung selbst verantwortlich.
