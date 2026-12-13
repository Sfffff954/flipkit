"""
Kommunikation mit dem Flipper Zero über die USB-CLI (serielle Schnittstelle).

Der Flipper Zero meldet sich als USB-CDC-Gerät (virtueller COM-Port) und bietet
eine Kommandozeile. Dateien werden binär-sicher mit dem CLI-Befehl
``storage write_chunk`` übertragen (so macht es auch die offizielle storage.py
aus der Flipper-Firmware).

Dieses Modul hat keine GUI-Abhängigkeiten und kann einzeln genutzt/getestet
werden. Einzige Abhängigkeit: pyserial.
"""

from __future__ import annotations

import os
import time
from typing import Callable, List, Optional, Tuple

import serial
import serial.tools.list_ports

# USB-Kennung des Flipper Zero (STM32 virtueller COM-Port)
FLIPPER_VID = 0x0483
FLIPPER_PID = 0x5740


class FlipperError(Exception):
    """Fehler bei einer Flipper-Operation (z. B. Storage-Fehler der CLI)."""


def find_flipper_ports() -> List[Tuple[str, str]]:
    """Gibt eine Liste (port, beschreibung) zurück.

    Flipper-Ports stehen zuerst, danach alle anderen seriellen Ports, damit die
    GUI auch bei abweichender USB-Kennung noch eine Auswahl anbieten kann.
    """
    flippers: List[Tuple[str, str]] = []
    others: List[Tuple[str, str]] = []
    for p in serial.tools.list_ports.comports():
        desc = p.description or ""
        is_flipper = (p.vid == FLIPPER_VID and p.pid == FLIPPER_PID) or (
            "flipper" in desc.lower()
        )
        label = "%s  (%s)" % (p.device, desc) if desc and desc != "n/a" else p.device
        if is_flipper:
            flippers.append((p.device, "Flipper Zero – " + label))
        else:
            others.append((p.device, label))
    return flippers + others


class FlipperStorage:
    """Serielle CLI-Verbindung zum Flipper Zero."""

    CLI_PROMPT = b">: "
    CLI_EOL = b"\r\n"

    def __init__(
        self,
        port: str,
        baudrate: int = 115200,
        idle_timeout: float = 3.0,
        hard_timeout: float = 60.0,
        chunk_size: int = 2048,
    ) -> None:
        self.portname = port
        self.baudrate = baudrate
        self.idle_timeout = idle_timeout
        self.hard_timeout = hard_timeout
        self.chunk_size = chunk_size
        self.port: Optional[serial.Serial] = None
        self._rx = bytearray()  # zu viel gelesene Bytes, die noch abgeholt werden

    # ------------------------------------------------------------------ #
    # Verbindung
    # ------------------------------------------------------------------ #
    def open(self) -> None:
        # Kurzer Read-Timeout, das logische Timeout steuern wir selbst in _read_until.
        self.port = serial.Serial(self.portname, self.baudrate, timeout=0.1)
        time.sleep(0.2)
        self._reset()
        # Prompt auslösen und einlesen, damit wir sauber aufsetzen.
        self.port.write(b"\r")
        self._read_until(self.CLI_PROMPT, idle=1.5)

    def close(self) -> None:
        if self.port is not None:
            try:
                if self.port.is_open:
                    self.port.write(b"\r")
                    self.port.close()
            except Exception:
                pass
        self.port = None

    @property
    def is_open(self) -> bool:
        return self.port is not None and self.port.is_open

    def __enter__(self) -> "FlipperStorage":
        self.open()
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ------------------------------------------------------------------ #
    # Low-Level-Lesen/Schreiben
    # ------------------------------------------------------------------ #
    def _reset(self) -> None:
        """Eingangspuffer (Gerät und eigener Puffer) leeren."""
        assert self.port is not None
        self.port.reset_input_buffer()
        self._rx.clear()

    def _recv(self, n: int) -> bytes:
        """Liest zuerst aus dem eigenen Puffer, dann vom Port."""
        if self._rx:
            take = bytes(self._rx[:n])
            del self._rx[:n]
            return take
        assert self.port is not None
        return self.port.read(n)

    def _read_until(
        self, suffix: bytes, idle: Optional[float] = None, hard: Optional[float] = None
    ) -> bytes:
        """Liest bis einschließlich ``suffix``. Was danach schon empfangen wurde,
        bleibt im Puffer für den nächsten Lesevorgang. Bricht nach ``idle`` s
        Funkstille oder dem harten Limit ab."""
        idle = self.idle_timeout if idle is None else idle
        hard = self.hard_timeout if hard is None else hard
        data = bytearray()
        start = time.time()
        last = start
        while True:
            chunk = self._recv(256)
            now = time.time()
            if chunk:
                data += chunk
                last = now
                idx = data.find(suffix, max(0, len(data) - len(chunk) - len(suffix)))
                if idx >= 0:
                    end = idx + len(suffix)
                    self._rx[0:0] = data[end:]
                    return bytes(data[:end])
            if (now - last) > idle or (now - start) > hard:
                return bytes(data)

    def _run(self, command: str, idle: Optional[float] = None) -> str:
        """Führt ein CLI-Kommando aus und gibt die Ausgabe (ohne Echo/Prompt)
        als Text zurück. Wirft keine Ausnahme bei Storage-Fehlern."""
        assert self.port is not None
        self._reset()
        self.port.write(command.encode("utf-8", "replace") + b"\r")
        raw = self._read_until(self.CLI_PROMPT, idle=idle)
        text = raw.decode("utf-8", "replace")
        # Erste Zeile ist das Echo des Kommandos, am Ende steht der Prompt.
        lines = text.split("\r\n")
        if lines and command.strip() in lines[0]:
            lines = lines[1:]
        out = "\r\n".join(lines)
        if out.endswith(self.CLI_PROMPT.decode()):
            out = out[: -len(self.CLI_PROMPT.decode())]
        return out.strip("\r\n")

    @staticmethod
    def _looks_like_error(text: str) -> bool:
        return "storage error" in text.lower() or "cannot" in text.lower()

    @staticmethod
    def _clean_error(text: str) -> str:
        for line in text.splitlines():
            if "error" in line.lower() or "cannot" in line.lower():
                return line.strip().rstrip(">: ").strip()
        return text.strip() or "unbekannter Fehler"

    # ------------------------------------------------------------------ #
    # Komfort-Operationen
    # ------------------------------------------------------------------ #
    def device_info(self) -> str:
        return self._run("device_info", idle=2.0)

    def list_dir(self, path: str) -> List[Tuple[str, str, Optional[int]]]:
        """Listet ein Verzeichnis. Rückgabe: (typ, name, groesse).
        typ ist "D" (Verzeichnis) oder "F" (Datei)."""
        out = self._run('storage list "%s"' % path)
        entries: List[Tuple[str, str, Optional[int]]] = []
        for line in out.splitlines():
            line = line.strip()
            if not line or line.lower().startswith("storage error"):
                continue
            if line.startswith("[D]"):
                entries.append(("D", line[3:].strip(), None))
            elif line.startswith("[F]"):
                rest = line[3:].strip()
                size: Optional[int] = None
                # Format: "name 1234b"
                parts = rest.rsplit(" ", 1)
                if len(parts) == 2 and parts[1].rstrip("b").isdigit():
                    rest = parts[0].strip()
                    size = int(parts[1].rstrip("b"))
                entries.append(("F", rest, size))
        return entries

    def mkdir(self, path: str) -> None:
        """Legt ein Verzeichnis an. 'Existiert bereits' wird ignoriert."""
        self._run('storage mkdir "%s"' % path)

    def ensure_dir(self, path: str) -> None:
        """Legt rekursiv alle fehlenden Elternverzeichnisse an."""
        path = "/" + path.strip("/")
        if path in ("/", "/ext", "/int", "/any"):
            return
        parts = path.strip("/").split("/")
        cur = ""
        for p in parts:
            cur += "/" + p
            if cur in ("/ext", "/int", "/any"):
                continue
            self.mkdir(cur)

    def remove(self, path: str) -> None:
        """Löscht Datei/Verzeichnis. Fehler werden ignoriert."""
        self._run('storage remove "%s"' % path)

    def send_file(
        self,
        local_path: str,
        remote_path: str,
        progress: Optional[Callable[[int, int], None]] = None,
    ) -> None:
        """Überträgt eine lokale Datei binär-sicher auf den Flipper.

        remote_path ist ein absoluter Pfad, z. B. /ext/badusb/payload.txt
        """
        with open(local_path, "rb") as fh:
            data = fh.read()
        self.send_bytes(data, remote_path, progress)

    def send_bytes(
        self,
        data: bytes,
        remote_path: str,
        progress: Optional[Callable[[int, int], None]] = None,
    ) -> None:
        """Schreibt Bytes als Datei auf den Flipper (write_chunk, binär-sicher)."""
        assert self.port is not None
        remote_path = "/" + remote_path.strip("/")
        dest_dir = remote_path.rsplit("/", 1)[0]
        if dest_dir and dest_dir not in ("", "/"):
            self.ensure_dir(dest_dir)
        # Vorhandene Datei entfernen, da write_chunk im Append-Modus schreibt.
        self.remove(remote_path)

        filesize = len(data)
        sent = 0
        if progress:
            progress(0, filesize)
        if filesize == 0:
            # Leere Datei anlegen: write_chunk mit 0 Bytes wird nicht unterstützt,
            # daher über 'storage write' + Strg+C.
            self.port.write(('storage write "%s"\r' % remote_path).encode("utf-8", "replace"))
            time.sleep(0.2)
            self.port.write(b"\x03")
            self._read_until(self.CLI_PROMPT, idle=1.5)
            return
        for off in range(0, filesize, self.chunk_size):
            block = data[off:off + self.chunk_size]
            if True:
                self._reset()
                cmd = 'storage write_chunk "%s" %d\r' % (remote_path, len(block))
                self.port.write(cmd.encode("utf-8", "replace"))
                # Echo-Zeile des Kommandos konsumieren.
                self._read_until(self.CLI_EOL, idle=1.5)
                # Bestätigungszeile ("Ready?") lesen – darf auch leer sein.
                ack = self._read_until(self.CLI_EOL, idle=1.5).decode(
                    "utf-8", "replace"
                )
                if self._looks_like_error(ack):
                    raise FlipperError(self._clean_error(ack))
                # Rohdaten senden.
                self.port.write(block)
                tail = self._read_until(self.CLI_PROMPT).decode("utf-8", "replace")
                if self._looks_like_error(tail):
                    raise FlipperError(self._clean_error(tail))
                sent += len(block)
                if progress:
                    progress(sent, filesize)

    def _read_exact(self, n: int, idle: Optional[float] = None) -> bytes:
        """Liest genau n Bytes (oder weniger bei Zeitüberschreitung)."""
        assert self.port is not None
        idle = self.idle_timeout if idle is None else idle
        data = bytearray()
        last = time.time()
        while len(data) < n:
            chunk = self._recv(n - len(data))
            if chunk:
                data += chunk
                last = time.time()
            elif time.time() - last > idle:
                break
        return bytes(data)

    def read_file(
        self, remote_path: str, progress: Optional[Callable[[int, int], None]] = None
    ) -> bytes:
        """Lädt eine Datei binär-sicher vom Flipper (``storage read_chunks``)."""
        assert self.port is not None
        remote_path = "/" + remote_path.strip("/")
        chunk = self.chunk_size
        self._reset()
        self.port.write(('storage read_chunks "%s" %d\r' % (remote_path, chunk)).encode("utf-8", "replace"))
        self._read_until(self.CLI_EOL, idle=1.5)  # Echo
        answer = self._read_until(self.CLI_EOL, idle=2.0).decode("utf-8", "replace")
        if self._looks_like_error(answer) or "size" not in answer.lower():
            self._read_until(self.CLI_PROMPT, idle=1.0)
            raise FlipperError("%s: %s" % (remote_path, self._clean_error(answer)))
        size = int(answer.split(":", 1)[1].strip())
        data = bytearray()
        if progress:
            progress(0, size)
        while len(data) < size:
            self._read_until(b"Ready?" + self.CLI_EOL, idle=2.0)
            self.port.write(b"y")
            n = min(chunk, size - len(data))
            block = self._read_exact(n)
            if len(block) < n:
                raise FlipperError("%s: Übertragung abgebrochen" % remote_path)
            data += block
            if progress:
                progress(len(data), size)
        self._read_until(self.CLI_PROMPT, idle=2.0)
        return bytes(data)

    def walk(self, path: str) -> List[Tuple[str, int]]:
        """Listet rekursiv alle Dateien unter path: [(pfad, groesse), ...]."""
        path = "/" + path.strip("/")
        result: List[Tuple[str, int]] = []
        for typ, name, size in self.list_dir(path):
            full = path.rstrip("/") + "/" + name
            if typ == "D":
                result.extend(self.walk(full))
            else:
                result.append((full, size or 0))
        return result

    def resync(self) -> None:
        """Bringt die CLI nach einer RPC-Sitzung wieder in einen sauberen Zustand."""
        assert self.port is not None
        time.sleep(0.3)
        self._reset()
        self.port.write(b"\r")
        if not self._read_until(self.CLI_PROMPT, idle=1.5).endswith(self.CLI_PROMPT):
            # Notfalls Port neu öffnen.
            self.close()
            self.open()


# ====================================================================== #
# Live-Bildschirm über das Flipper-RPC-Protokoll (Protobuf)
# ====================================================================== #
# Feldnummern aus flipperzero-protobuf (flipper.proto / gui.proto):
MAIN_COMMAND_ID = 1
MAIN_STOP_SESSION = 19
MAIN_GUI_START_SCREEN_STREAM = 20
MAIN_GUI_STOP_SCREEN_STREAM = 21
MAIN_GUI_SCREEN_FRAME = 22
MAIN_GUI_SEND_INPUT_EVENT = 23

KEY_UP, KEY_DOWN, KEY_RIGHT, KEY_LEFT, KEY_OK, KEY_BACK = range(6)
TYPE_PRESS, TYPE_RELEASE, TYPE_SHORT, TYPE_LONG, TYPE_REPEAT = range(5)

SCREEN_W, SCREEN_H = 128, 64


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _field_varint(tag: int, value: int) -> bytes:
    return _varint(tag << 3) + _varint(value)


def _field_bytes(tag: int, payload: bytes) -> bytes:
    return _varint((tag << 3) | 2) + _varint(len(payload)) + payload


def _read_varint(buf: bytes, pos: int) -> Tuple[int, int]:
    result = shift = 0
    while True:
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, pos
        shift += 7


def parse_fields(buf: bytes) -> dict:
    """Minimaler Protobuf-Decoder: {feldnummer: wert} (letzter Wert gewinnt)."""
    fields: dict = {}
    pos = 0
    while pos < len(buf):
        key, pos = _read_varint(buf, pos)
        tag, wire = key >> 3, key & 7
        if wire == 0:
            val, pos = _read_varint(buf, pos)
        elif wire == 2:
            ln, pos = _read_varint(buf, pos)
            val = buf[pos:pos + ln]
            pos += ln
        elif wire == 5:
            val = buf[pos:pos + 4]
            pos += 4
        elif wire == 1:
            val = buf[pos:pos + 8]
            pos += 8
        else:
            raise ValueError("Unbekannter Protobuf-Wire-Typ %d" % wire)
        fields[tag] = val
    return fields


def frame_pixel(data: bytes, x: int, y: int) -> bool:
    """Pixel aus einem 128x64-Frame (8 Seiten à 128 Bytes, LSB oben)."""
    return bool((data[(y // 8) * SCREEN_W + x] >> (y % 8)) & 1)


class ScreenSession:
    """Startet eine RPC-Sitzung, empfängt Bildschirm-Frames und sendet Tasten.

    Während die Sitzung läuft, gehört der serielle Port ausschließlich ihr.
    """

    def __init__(self, storage: FlipperStorage) -> None:
        self.storage = storage
        self.port = storage.port
        self._next_id = 1
        self._buf = bytearray()

    def _send(self, content_tag: int, payload: bytes = b"") -> None:
        main = _field_varint(MAIN_COMMAND_ID, self._next_id) + _field_bytes(content_tag, payload)
        self._next_id += 1
        self.port.write(_varint(len(main)) + main)

    def start(self) -> None:
        self.storage._reset()
        self.port.write(b"start_rpc_session\r")
        # Echo der Kommandozeile abwarten, danach spricht der Flipper Protobuf.
        self.storage._read_until(b"\n", idle=1.5)
        self._buf = bytearray(self.storage._rx)
        self.storage._rx.clear()
        self._send(MAIN_GUI_START_SCREEN_STREAM)

    def send_input(self, key: int, typ: int) -> None:
        self._send(MAIN_GUI_SEND_INPUT_EVENT, _field_varint(1, key) + _field_varint(2, typ))

    def _try_parse(self) -> Optional[bytes]:
        """Versucht eine komplette Nachricht aus dem Puffer zu lösen."""
        try:
            ln, pos = _read_varint(self._buf, 0)
        except IndexError:
            return None
        if len(self._buf) - pos < ln:
            return None
        msg = bytes(self._buf[pos:pos + ln])
        del self._buf[:pos + ln]
        return msg

    def read_frame(self, timeout: float = 0.1) -> Optional[Tuple[bytes, int]]:
        """Liefert (daten, orientierung) des nächsten Frames oder None."""
        end = time.time() + timeout
        while True:
            msg = self._try_parse()
            while msg is not None:
                fields = parse_fields(msg)
                if MAIN_GUI_SCREEN_FRAME in fields:
                    frame = parse_fields(fields[MAIN_GUI_SCREEN_FRAME])
                    data = frame.get(1, b"")
                    if len(data) >= SCREEN_W * SCREEN_H // 8:
                        return bytes(data), int(frame.get(2, 0))
                msg = self._try_parse()
            chunk = self.port.read(4096)
            if chunk:
                self._buf += chunk
            elif time.time() > end:
                return None

    def stop(self) -> None:
        try:
            self._send(MAIN_GUI_STOP_SCREEN_STREAM)
            time.sleep(0.1)
            self._send(MAIN_STOP_SESSION)
        except Exception:
            pass
        self.storage.resync()
