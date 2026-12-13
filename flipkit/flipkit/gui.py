"""
FlipKit 3 – GUI für den Flipper Zero (PyQt6).

Seiten:
  Start        – Verbindungsstatus, Geräteinfo, Speicherplatz, Schnellzugriffe
  Dateien      – Drag & Drop-Upload, Dateibrowser auf dem Flipper, Download
  Bildschirm   – Live-Bildschirm des Flipper mit Steuerkreuz und Screenshots
  BadUSB       – DuckyScript-Editor (Zeilennummern, Autovervollständigung,
                 Prüfung, Testlauf, Bausteine, eigene Vorlagen)
  Apps bauen   – .fap-Apps mit uFBT bauen und starten
  Backup       – SD-Karte sichern und wiederherstellen
  Protokoll    – alle Meldungen
"""

from __future__ import annotations

import datetime
import json
import os
import queue
import re
import time
import zipfile
from typing import Callable, Dict, List, Optional

from PyQt6.QtCore import QSettings, Qt, QThread, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import builder, ducky
from .flipper import (
    TYPE_LONG,
    TYPE_PRESS,
    TYPE_RELEASE,
    TYPE_SHORT,
    FlipperStorage,
    KEY_BACK,
    KEY_DOWN,
    KEY_LEFT,
    KEY_OK,
    KEY_RIGHT,
    KEY_UP,
    ScreenSession,
    find_flipper_ports,
)
from .widgets import (
    ACCENT,
    QSS,
    CodeEditor,
    DropZone,
    ScreenView,
    Toast,
    button,
    card,
    human,
    label,
    mono_font,
    repolish,
)

P_HOME, P_FILES, P_SCREEN, P_BADUSB, P_BUILD, P_BACKUP, P_LOG = range(7)


# ---------------------------------------------------------------------- #
# Threads
# ---------------------------------------------------------------------- #
class Task(QThread):
    """Führt eine Funktion im Hintergrund aus."""

    log = pyqtSignal(str)
    progress = pyqtSignal(int, int)
    done = pyqtSignal(object)
    fail = pyqtSignal(str)

    def __init__(self, fn: Callable[["Task"], object]) -> None:
        super().__init__()
        self._fn = fn

    def run(self) -> None:
        try:
            self.done.emit(self._fn(self))
        except Exception as exc:  # noqa: BLE001
            self.fail.emit(str(exc) or exc.__class__.__name__)


class ScreenThread(QThread):
    """Hält die RPC-Sitzung für den Live-Bildschirm."""

    frame = pyqtSignal(bytes, int)
    fail = pyqtSignal(str)

    def __init__(self, storage: FlipperStorage) -> None:
        super().__init__()
        self.storage = storage
        self.inputs: "queue.Queue" = queue.Queue()
        self.running = True

    def run(self) -> None:
        sess = ScreenSession(self.storage)
        try:
            sess.start()
            while self.running:
                while not self.inputs.empty():
                    sess.send_input(*self.inputs.get())
                f = sess.read_frame(0.05)
                if f:
                    self.frame.emit(f[0], f[1])
        except Exception as exc:  # noqa: BLE001
            self.fail.emit(str(exc) or exc.__class__.__name__)
        finally:
            try:
                sess.stop()
            except Exception as exc:  # noqa: BLE001
                self.fail.emit("Beenden der Bildschirm-Sitzung: %s" % exc)


def parse_info(text: str) -> Dict[str, str]:
    d: Dict[str, str] = {}
    for line in text.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            d[k.strip().lower()] = v.strip()
    return d


# ---------------------------------------------------------------------- #
# Hauptfenster
# ---------------------------------------------------------------------- #
class MainWindow(QMainWindow):
    PAGES = [
        ("⌂   Start", P_HOME),
        ("⇪   Dateien", P_FILES),
        ("▣   Bildschirm", P_SCREEN),
        ("⌨   BadUSB", P_BADUSB),
        ("⚙   Apps bauen", P_BUILD),
        ("⛁   Backup", P_BACKUP),
        ("≡   Protokoll", P_LOG),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("FlipKit – Flipper Zero Toolkit")
        self.resize(1220, 800)
        self.setMinimumSize(980, 660)

        self.settings = QSettings("FlipKit", "FlipKit")
        self.storage: Optional[FlipperStorage] = None
        self.device_info: Dict[str, str] = {}
        self._busy = False
        self._task: Optional[Task] = None
        self._screen: Optional[ScreenThread] = None
        self._press_t: Dict[int, float] = {}
        self._frames = 0
        self._action_buttons: List[QPushButton] = []
        self._failed_ports: set = set()
        self.queue: List[str] = []
        self.remote_path = self.settings.value("remote_path", "/ext") or "/ext"
        self.app_dir = ""
        self._sim_steps: List[ducky.Step] = []
        self._sim_i = 0
        self._sim_running = False

        self._build_ui()
        self.toast = Toast(self)
        self._shortcuts()
        self._restore()
        self.refresh_ports()
        self._update_conn_ui()

        self._poll = QTimer(self)
        self._poll.timeout.connect(self._poll_ports)
        self._poll.start(1500)
        QTimer.singleShot(300, self._poll_ports)

    # ================================================================== #
    # Aufbau
    # ================================================================== #
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)

        side = QWidget()
        side.setObjectName("sidebar")
        side.setFixedWidth(220)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(0, 0, 0, 12)
        brand = label("<span style='color:%s'>Flip</span>Kit" % ACCENT, "brand")
        brand.setTextFormat(Qt.TextFormat.RichText)
        sv.addWidget(brand)
        sv.addWidget(label("Flipper Zero Toolkit", "brandSub"))
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        for text, _ in self.PAGES:
            self.nav.addItem(QListWidgetItem(text))
        self.nav.currentRowChanged.connect(self._go)
        sv.addWidget(self.nav, 1)
        self.side_status = label("", "muted", wrap=True)
        self.side_status.setStyleSheet("padding: 10px 18px;")
        sv.addWidget(self.side_status)
        h.addWidget(side)

        self.stack = QStackedWidget()
        for page in (self._page_home, self._page_files, self._page_screen, self._page_badusb,
                     self._page_build, self._page_backup, self._page_log):
            self.stack.addWidget(page())
        h.addWidget(self.stack, 1)
        self.setCentralWidget(root)

        self.busy_bar = QProgressBar()
        self.busy_bar.setRange(0, 0)
        self.busy_bar.setFixedWidth(140)
        self.busy_bar.hide()
        self.statusBar().addPermanentWidget(self.busy_bar)
        self.nav.setCurrentRow(0)

    def _page(self, title: str, subtitle: str):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(32, 26, 32, 22)
        v.setSpacing(14)
        v.addWidget(label(title, "h1"))
        v.addWidget(label(subtitle, "sub", wrap=True))
        return w, v

    # ---- Start --------------------------------------------------------- #
    def _page_home(self) -> QWidget:
        w, v = self._page("Willkommen 👋", "Steck deinen Flipper Zero per USB an – FlipKit verbindet sich automatisch.")

        c = card()
        cl = QHBoxLayout(c)
        cl.setContentsMargins(24, 22, 24, 22)
        cl.setSpacing(22)
        self.home_dot = label("●")
        self.home_dot.setStyleSheet("font-size: 40pt;")
        cl.addWidget(self.home_dot, 0, Qt.AlignmentFlag.AlignTop)
        info = QVBoxLayout()
        self.home_title = label("", "big")
        self.home_sub = label("", "muted", wrap=True)
        info.addWidget(self.home_title)
        info.addWidget(self.home_sub)
        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(6)
        self.info_vals: Dict[str, QLabel] = {}
        for i, (key, title) in enumerate([("name", "Name"), ("fw", "Firmware"), ("hw", "Hardware"),
                                          ("port", "Port"), ("sd", "SD-Karte")]):
            grid.addWidget(label(title, "key"), i // 2, (i % 2) * 2)
            val = label("—", "val")
            self.info_vals[key] = val
            grid.addWidget(val, i // 2, (i % 2) * 2 + 1)
        info.addSpacing(8)
        info.addLayout(grid)
        self.sd_bar = QProgressBar()
        self.sd_bar.setRange(0, 1000)
        self.sd_bar.hide()
        info.addWidget(self.sd_bar)
        cl.addLayout(info, 1)

        right = QVBoxLayout()
        self.btn_connect = button("Verbinden", "primary")
        self.btn_connect.clicked.connect(self._toggle_connect)
        right.addWidget(self.btn_connect)
        prow = QHBoxLayout()
        self.port_combo = QComboBox()
        self.port_combo.setMinimumWidth(230)
        self.port_combo.setToolTip("Serieller Port (wird normalerweise automatisch gewählt)")
        prow.addWidget(self.port_combo)
        self.btn_refresh = button("↻", tip="Ports neu suchen")
        self.btn_refresh.setFixedWidth(40)
        self.btn_refresh.clicked.connect(self.refresh_ports)
        prow.addWidget(self.btn_refresh)
        right.addLayout(prow)
        self.chk_auto = QCheckBox("Automatisch verbinden")
        self.chk_auto.setChecked(self.settings.value("autoconnect", True, type=bool))
        self.chk_auto.toggled.connect(lambda on: self.settings.setValue("autoconnect", on))
        right.addWidget(self.chk_auto)
        right.addStretch(1)
        cl.addLayout(right)
        v.addWidget(c)

        v.addWidget(label("Was möchtest du tun?", "h2"))
        tiles = QGridLayout()
        tiles.setSpacing(12)
        for i, (icon, title, desc, page) in enumerate([
            ("⇪", "Dateien", "Hoch- und herunterladen per Drag && Drop.", P_FILES),
            ("▣", "Live-Bildschirm", "Flipper am PC sehen und steuern.", P_SCREEN),
            ("⌨", "BadUSB-Skript", "Editor mit Prüfung und Testlauf.", P_BADUSB),
            ("⚙", "App bauen", ".fap kompilieren und starten.", P_BUILD),
            ("⛁", "Backup", "SD-Karte sichern und zurückspielen.", P_BACKUP),
            ("≡", "Protokoll", "Alle Meldungen auf einen Blick.", P_LOG),
        ]):
            t = button("%s   %s\n\n%s" % (icon, title, desc), "tile")
            t.setMinimumHeight(96)
            t.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            t.clicked.connect(lambda _=False, p=page: self.nav.setCurrentRow(p))
            tiles.addWidget(t, i // 3, i % 3)
        v.addLayout(tiles)

        tip = card()
        tl = QVBoxLayout(tip)
        tl.setContentsMargins(20, 12, 20, 12)
        tl.addWidget(label(
            "💡 qFlipper und lab.flipper.net schließen, solange FlipKit verbunden ist. "
            "Klappt der Zugriff nicht: <b>sudo usermod -aG uucp $USER</b> und neu anmelden. "
            "Tastenkürzel: <b>Strg+1…7</b> wechselt die Seite.",
            "muted", wrap=True))
        v.addWidget(tip)
        v.addStretch(1)
        return w

    # ---- Dateien ------------------------------------------------------- #
    def _page_files(self) -> QWidget:
        w, v = self._page("Dateien", "Links Dateien reinziehen, rechts den Ordner auf dem Flipper öffnen, dann hochladen. "
                                     "Zum Herunterladen rechts Dateien markieren.")
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setHandleWidth(14)

        left = card()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(18, 18, 18, 18)
        ll.addWidget(label("Vom Computer", "h2"))
        self.drop = DropZone("Dateien hierher ziehen", "oder klicken zum Auswählen")
        self.drop.files_dropped.connect(self._queue_add)
        ll.addWidget(self.drop)
        self.queue_list = QListWidget()
        self.queue_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        ll.addWidget(self.queue_list, 1)
        qrow = QHBoxLayout()
        self.queue_info = label("Keine Dateien", "muted")
        qrow.addWidget(self.queue_info, 1)
        b_rm = button("Entfernen", tip="Ausgewählte entfernen (Entf)")
        b_rm.clicked.connect(self._queue_remove)
        b_clear = button("Leeren")
        b_clear.clicked.connect(self._queue_clear)
        qrow.addWidget(b_rm)
        qrow.addWidget(b_clear)
        ll.addLayout(qrow)
        QShortcut(QKeySequence.StandardKey.Delete, self.queue_list, activated=self._queue_remove)
        split.addWidget(left)

        right = card()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(18, 18, 18, 18)
        rl.addWidget(label("Auf dem Flipper", "h2"))
        chips = QHBoxLayout()
        chips.setSpacing(6)
        for name, path in [("apps", "/ext/apps"), ("subghz", "/ext/subghz"), ("nfc", "/ext/nfc"),
                           ("infrared", "/ext/infrared"), ("badusb", "/ext/badusb"),
                           ("music", "/ext/music_player")]:
            ch = button(name, "chip", tip=path)
            ch.clicked.connect(lambda _=False, p=path: self._browse(p))
            chips.addWidget(ch)
        chips.addStretch(1)
        rl.addLayout(chips)
        prow = QHBoxLayout()
        self.b_up = button("↑", tip="Eine Ebene hoch")
        self.b_up.setFixedWidth(40)
        self.b_up.clicked.connect(self._browse_up)
        self.path_edit = QLineEdit(self.remote_path)
        self.path_edit.returnPressed.connect(lambda: self._browse(self.path_edit.text()))
        self.b_reload = button("↻", tip="Neu laden")
        self.b_reload.setFixedWidth(40)
        self.b_reload.clicked.connect(lambda: self._browse(self.remote_path))
        self.b_mkdir = button("＋ Ordner", tip="Neuen Ordner anlegen")
        self.b_mkdir.clicked.connect(self._remote_mkdir)
        for x in (self.b_up, self.path_edit, self.b_reload, self.b_mkdir):
            prow.addWidget(x)
        rl.addLayout(prow)
        self.remote_list = QListWidget()
        self.remote_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.remote_list.itemDoubleClicked.connect(self._remote_open)
        rl.addWidget(self.remote_list, 1)
        drow = QHBoxLayout()
        self.b_download = button("⇩  Herunterladen", tip="Markierte Dateien/Ordner auf den PC laden")
        self.b_download.clicked.connect(self._remote_download)
        drow.addWidget(self.b_download)
        drow.addStretch(1)
        self.b_delete = button("Löschen", "danger")
        self.b_delete.clicked.connect(self._remote_delete)
        drow.addWidget(self.b_delete)
        rl.addLayout(drow)
        split.addWidget(right)
        split.setSizes([500, 580])
        v.addWidget(split, 1)

        bar = QHBoxLayout()
        self.upload_progress = QProgressBar()
        self.upload_progress.setRange(0, 1000)
        self.upload_label = label("", "muted")
        pv = QVBoxLayout()
        pv.addWidget(self.upload_label)
        pv.addWidget(self.upload_progress)
        bar.addLayout(pv, 1)
        self.btn_upload = button("Hochladen", "primary")
        self.btn_upload.setMinimumWidth(260)
        self.btn_upload.clicked.connect(self._do_upload)
        bar.addWidget(self.btn_upload)
        v.addLayout(bar)

        self._action_buttons += [self.btn_upload, self.b_reload, self.b_mkdir, self.b_delete,
                                 self.b_up, self.b_download]
        self._refresh_queue()
        return w

    # ---- Bildschirm ---------------------------------------------------- #
    def _page_screen(self) -> QWidget:
        w, v = self._page("Live-Bildschirm", "Der Bildschirm deines Flipper in Echtzeit. Steuern mit dem Steuerkreuz "
                                             "oder der Tastatur: Pfeile/WASD, Enter = OK, Rücktaste/Esc = Zurück.")
        row = QHBoxLayout()
        row.setSpacing(18)
        sc = card()
        sl = QVBoxLayout(sc)
        sl.setContentsMargins(12, 12, 12, 12)
        self.screen_view = ScreenView()
        self.screen_view.key_event.connect(self._screen_key)
        sl.addWidget(self.screen_view, 1)
        self.screen_info = label("", "muted")
        self.screen_info.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sl.addWidget(self.screen_info)
        row.addWidget(sc, 1)

        ctrl = card()
        cl = QVBoxLayout(ctrl)
        cl.setContentsMargins(20, 18, 20, 18)
        cl.setSpacing(12)
        cl.addWidget(label("Steuerung", "h2"))
        pad = QGridLayout()
        pad.setSpacing(8)

        def padbtn(text: str, key: int, name: str = "pad") -> QPushButton:
            b = button(text, name)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            if name:
                b.setFixedSize(58, 58)
            b.pressed.connect(lambda k=key: self._screen_key(k, True))
            b.released.connect(lambda k=key: self._screen_key(k, False))
            return b

        pad.addWidget(padbtn("▲", KEY_UP), 0, 1)
        pad.addWidget(padbtn("◀", KEY_LEFT), 1, 0)
        pad.addWidget(padbtn("OK", KEY_OK, "padOk"), 1, 1)
        pad.addWidget(padbtn("▶", KEY_RIGHT), 1, 2)
        pad.addWidget(padbtn("▼", KEY_DOWN), 2, 1)
        padrow = QHBoxLayout()
        padrow.addStretch(1)
        padrow.addLayout(pad)
        padrow.addStretch(1)
        cl.addLayout(padrow)
        back = padbtn("↩  Zurück", KEY_BACK, "")
        cl.addWidget(back)
        cl.addWidget(label("Lange gedrückt halten = langer Tastendruck.", "muted", wrap=True))
        cl.addSpacing(8)
        self.btn_screen = button("▶  Starten", "primary")
        self.btn_screen.clicked.connect(self._toggle_screen)
        cl.addWidget(self.btn_screen)
        b_shot = button("📷  Screenshot speichern")
        b_shot.clicked.connect(self._screenshot)
        b_copy = button("In Zwischenablage")
        b_copy.clicked.connect(self._screenshot_copy)
        cl.addWidget(b_shot)
        cl.addWidget(b_copy)
        cl.addStretch(1)
        ctrl.setFixedWidth(270)
        row.addWidget(ctrl)
        v.addLayout(row, 1)
        return w

    # ---- BadUSB -------------------------------------------------------- #
    def _page_badusb(self) -> QWidget:
        w, v = self._page("BadUSB-Skripte", "Schreibe DuckyScript mit Autovervollständigung (ab 2 Buchstaben oder Strg+Leertaste). "
                                            "Fehler werden sofort markiert, der Testlauf zeigt, was getippt würde.")

        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(label("Vorlage:", "muted"))
        self.template_combo = QComboBox()
        self.template_combo.setMinimumWidth(240)
        top.addWidget(self.template_combo)
        b_tpl = button("Übernehmen")
        b_tpl.clicked.connect(self._load_template)
        top.addWidget(b_tpl)
        b_tplmenu = button("Vorlagen ▾")
        m = QMenu(b_tplmenu)
        m.addAction("Aktuelles Skript als Vorlage speichern …", self._save_as_template)
        m.addAction("Ausgewählte eigene Vorlage löschen", self._delete_template)
        m.addAction("Vorlagen-Ordner öffnen", lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(ducky.user_template_dir())))
        b_tplmenu.setMenu(m)
        top.addWidget(b_tplmenu)
        b_open = button("Öffnen ▾")
        om = QMenu(b_open)
        om.addAction("Vom Computer …", self._open_ducky)
        om.addAction("Vom Flipper (/ext/badusb) …", self._open_ducky_flipper)
        b_open.setMenu(om)
        top.addWidget(b_open)
        top.addStretch(1)
        top.addWidget(label("Name:", "muted"))
        self.badusb_name = QLineEdit(self.settings.value("badusb_name", "mein_skript") or "mein_skript")
        self.badusb_name.setFixedWidth(190)
        top.addWidget(self.badusb_name)
        top.addWidget(label(".txt", "muted"))
        v.addLayout(top)
        self._fill_templates()

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setHandleWidth(14)
        ed_card = card()
        el = QVBoxLayout(ed_card)
        el.setContentsMargins(4, 4, 4, 4)
        el.setSpacing(0)
        self.editor = CodeEditor()
        self.editor.setPlaceholderText("REM Hier dein Skript …")
        el.addWidget(self.editor, 1)
        self.ducky_status = label("", "muted")
        self.ducky_status.setStyleSheet("padding: 6px 10px;")
        el.addWidget(self.ducky_status)
        self._check_timer = QTimer(self)
        self._check_timer.setSingleShot(True)
        self._check_timer.timeout.connect(self._ducky_check)
        self.editor.textChanged.connect(lambda: self._check_timer.start(250))
        split.addWidget(ed_card)

        side = card()
        sl = QVBoxLayout(side)
        sl.setContentsMargins(10, 8, 10, 10)
        self.side_tabs = QTabWidget()
        self.side_tabs.setUsesScrollButtons(False)
        self.side_tabs.tabBar().setExpanding(True)
        self.side_tabs.addTab(self._tab_commands(), "Befehle")
        self.side_tabs.addTab(self._tab_snippets(), "Bausteine")
        self.side_tabs.addTab(self._tab_problems(), "Probleme")
        self.side_tabs.addTab(self._tab_simulator(), "Testlauf")
        sl.addWidget(self.side_tabs)
        side.setMinimumWidth(400)
        split.addWidget(side)
        split.setSizes([640, 420])
        v.addWidget(split, 1)

        bot = QHBoxLayout()
        bot.addWidget(label("⚠ Nur auf eigenen oder freigegebenen Geräten verwenden.", "muted"), 1)
        b_layout = button("⌨  Tastaturlayout", tip="Zeigt, welche Layouts auf dem Flipper liegen und wo man sie einstellt")
        b_layout.clicked.connect(self._check_layouts)
        bot.addWidget(b_layout)
        b_save = button("Speichern …", tip="Strg+S")
        b_save.clicked.connect(self._save_ducky_local)
        bot.addWidget(b_save)
        self.btn_badusb_upload = button("Auf Flipper laden", "primary", tip="Strg+U")
        self.btn_badusb_upload.setMinimumWidth(200)
        self.btn_badusb_upload.clicked.connect(self._upload_ducky)
        bot.addWidget(self.btn_badusb_upload)
        v.addLayout(bot)
        self._action_buttons += [self.btn_badusb_upload, b_layout]
        return w

    def _tab_commands(self) -> QWidget:
        w = QWidget()
        l = QVBoxLayout(w)
        l.setContentsMargins(0, 8, 0, 0)
        self.cmd_search = QLineEdit()
        self.cmd_search.setPlaceholderText("Suchen … (z. B. pause, strg, maus, lauter)")
        self.cmd_search.textChanged.connect(self._filter_cmds)
        l.addWidget(self.cmd_search)
        self.cmd_list = QListWidget()
        self.cmd_list.setWordWrap(True)
        self.cmd_list.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.cmd_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for group, cmds in ducky.COMMAND_GROUPS.items():
            head = QListWidgetItem(group.upper())
            head.setFlags(Qt.ItemFlag.NoItemFlags)
            head.setForeground(QColor("#6c7079"))
            f = head.font()
            f.setBold(True)
            f.setPointSize(8)
            head.setFont(f)
            head.setData(Qt.ItemDataRole.UserRole + 1, "header")
            self.cmd_list.addItem(head)
            for text, desc in cmds:
                it = QListWidgetItem("%s\n%s" % (text.strip(), desc))
                it.setData(Qt.ItemDataRole.UserRole, text)
                it.setData(Qt.ItemDataRole.UserRole + 2, group.lower())
                it.setToolTip("Doppelklick zum Einfügen")
                self.cmd_list.addItem(it)
        self.cmd_list.itemDoubleClicked.connect(self._cmd_activate)
        self.cmd_list.itemActivated.connect(self._cmd_activate)
        l.addWidget(self.cmd_list, 1)
        l.addWidget(label("Doppelklick fügt den Befehl in eine neue Zeile ein.", "muted", wrap=True))
        return w

    def _tab_snippets(self) -> QWidget:
        w = QWidget()
        l = QVBoxLayout(w)
        l.setContentsMargins(0, 8, 0, 0)
        l.addWidget(label("Fertige Bausteine für häufige Aufgaben. Doppelklick fügt sie ein.", "muted", wrap=True))
        self.snip_list = QListWidget()
        self.snip_list.setWordWrap(True)
        self.snip_list.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.snip_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for name, code in ducky.SNIPPETS.items():
            it = QListWidgetItem("%s\n%s" % (name, code.strip().replace("\n", "  ·  ")))
            it.setData(Qt.ItemDataRole.UserRole, code)
            self.snip_list.addItem(it)
        self.snip_list.itemDoubleClicked.connect(
            lambda it: self.editor.insert_line(it.data(Qt.ItemDataRole.UserRole)))
        l.addWidget(self.snip_list, 1)
        return w

    def _tab_problems(self) -> QWidget:
        w = QWidget()
        l = QVBoxLayout(w)
        l.setContentsMargins(0, 8, 0, 0)
        self.problem_list = QListWidget()
        self.problem_list.setWordWrap(True)
        self.problem_list.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.problem_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.problem_list.itemClicked.connect(
            lambda it: it.data(Qt.ItemDataRole.UserRole) and self.editor.goto_line(it.data(Qt.ItemDataRole.UserRole)))
        l.addWidget(self.problem_list, 1)
        l.addWidget(label("Klick auf einen Eintrag springt zur Zeile.", "muted"))
        return w

    def _tab_simulator(self) -> QWidget:
        w = QWidget()
        l = QVBoxLayout(w)
        l.setContentsMargins(0, 8, 0, 0)
        self.sim_summary = label("", "muted", wrap=True)
        l.addWidget(self.sim_summary)
        l.addWidget(label("So sähe es am Zielrechner aus:", "muted"))
        self.sim_preview = QPlainTextEdit()
        self.sim_preview.setReadOnly(True)
        self.sim_preview.setFont(mono_font(10))
        self.sim_preview.setStyleSheet("background:#0e0f12; color:#e6e6e6;")
        self.sim_preview.setMaximumHeight(140)
        l.addWidget(self.sim_preview)
        row = QHBoxLayout()
        self.btn_sim = button("▶  Testlauf", "primary")
        self.btn_sim.clicked.connect(self._sim_toggle)
        row.addWidget(self.btn_sim)
        self.sim_speed = QComboBox()
        self.sim_speed.addItems(["Echtzeit", "2× schneller", "5× schneller", "Sofort"])
        self.sim_speed.setCurrentIndex(1)
        row.addWidget(self.sim_speed)
        l.addLayout(row)
        self.sim_list = QListWidget()
        self.sim_list.setWordWrap(True)
        self.sim_list.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.sim_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.sim_list.itemClicked.connect(
            lambda it: self.editor.goto_line(it.data(Qt.ItemDataRole.UserRole)))
        l.addWidget(self.sim_list, 1)
        self._sim_timer = QTimer(self)
        self._sim_timer.setSingleShot(True)
        self._sim_timer.timeout.connect(self._sim_step)
        return w

    # ---- Apps bauen ---------------------------------------------------- #
    def _page_build(self) -> QWidget:
        w, v = self._page("Apps bauen", "Eigene Flipper-Apps (.fap) in drei Schritten kompilieren – mit uFBT, dem offiziellen Build-Tool.")
        steps = QHBoxLayout()
        steps.setSpacing(14)

        s1 = card()
        l1 = QVBoxLayout(s1)
        l1.setContentsMargins(18, 16, 18, 16)
        l1.addWidget(label("① Werkzeug", "h2"))
        self.ufbt_status = label("", wrap=True)
        l1.addWidget(self.ufbt_status)
        l1.addStretch(1)
        self.btn_install_ufbt = button("uFBT installieren")
        self.btn_install_ufbt.clicked.connect(self._install_ufbt)
        self.btn_update_sdk = button("SDK aktualisieren")
        self.btn_update_sdk.clicked.connect(self._update_sdk)
        l1.addWidget(self.btn_install_ufbt)
        l1.addWidget(self.btn_update_sdk)
        steps.addWidget(s1, 1)

        s2 = card()
        l2 = QVBoxLayout(s2)
        l2.setContentsMargins(18, 16, 18, 16)
        l2.addWidget(label("② App-Ordner", "h2"))
        self.app_dir_label = label("Noch kein Ordner gewählt", "muted", wrap=True)
        l2.addWidget(self.app_dir_label)
        l2.addStretch(1)
        b_pick = button("Ordner wählen …")
        b_pick.clicked.connect(self._pick_app_dir)
        self.btn_create = button("＋ Neue App erstellen")
        self.btn_create.clicked.connect(self._create_app)
        l2.addWidget(b_pick)
        l2.addWidget(self.btn_create)
        steps.addWidget(s2, 1)

        s3 = card()
        l3 = QVBoxLayout(s3)
        l3.setContentsMargins(18, 16, 18, 16)
        l3.addWidget(label("③ Bauen", "h2"))
        l3.addWidget(label("„Bauen & starten“ lädt die App per USB auf den Flipper und öffnet sie dort.", "muted", wrap=True))
        l3.addStretch(1)
        self.btn_build = button("Nur bauen")
        self.btn_build.clicked.connect(lambda: self._run_build(False))
        self.btn_launch = button("▶  Bauen && starten", "primary")
        self.btn_launch.clicked.connect(lambda: self._run_build(True))
        l3.addWidget(self.btn_build)
        l3.addWidget(self.btn_launch)
        steps.addWidget(s3, 1)
        v.addLayout(steps)

        con = card()
        cl = QVBoxLayout(con)
        cl.setContentsMargins(4, 4, 4, 4)
        self.build_console = QPlainTextEdit()
        self.build_console.setReadOnly(True)
        self.build_console.setFont(mono_font(9))
        self.build_console.setStyleSheet("border:none; background:#0e0f12; color:#c8ccd4; padding:10px;")
        self.build_console.setPlaceholderText("Build-Ausgabe erscheint hier …")
        cl.addWidget(self.build_console)
        v.addWidget(con, 1)

        res = QHBoxLayout()
        self.fap_label = label("", "muted")
        self.btn_open_dist = button("Ordner öffnen")
        self.btn_open_dist.hide()
        self.btn_open_dist.clicked.connect(self._open_dist)
        res.addWidget(self.fap_label, 1)
        res.addWidget(self.btn_open_dist)
        v.addLayout(res)

        self._action_buttons += [self.btn_install_ufbt, self.btn_update_sdk, self.btn_create,
                                 self.btn_build, self.btn_launch]
        self._refresh_ufbt_status()
        return w

    # ---- Backup -------------------------------------------------------- #
    def _page_backup(self) -> QWidget:
        w, v = self._page("Backup", "Sichere die SD-Karte deines Flipper als ZIP auf dem PC – und spiel sie bei Bedarf zurück.")
        row = QHBoxLayout()
        row.setSpacing(14)

        b = card()
        bl = QVBoxLayout(b)
        bl.setContentsMargins(18, 16, 18, 16)
        bl.addWidget(label("Sichern", "h2"))
        bl.addWidget(label("Wähle die Ordner aus, die gesichert werden sollen:", "muted", wrap=True))
        self.backup_list = QListWidget()
        bl.addWidget(self.backup_list, 1)
        r = QHBoxLayout()
        b_all = button("Alle")
        b_all.clicked.connect(lambda: self._backup_check_all(True))
        b_none = button("Keine")
        b_none.clicked.connect(lambda: self._backup_check_all(False))
        self.b_backup_reload = button("↻", tip="Ordner neu laden")
        self.b_backup_reload.setFixedWidth(40)
        self.b_backup_reload.clicked.connect(self._backup_load)
        r.addWidget(b_all)
        r.addWidget(b_none)
        r.addStretch(1)
        r.addWidget(self.b_backup_reload)
        bl.addLayout(r)
        bl.addWidget(label("Tipp: „apps“ und „update“ sind oft groß und lassen sich neu laden.", "muted", wrap=True))
        self.btn_backup = button("⛁  Backup erstellen …", "primary")
        self.btn_backup.clicked.connect(self._do_backup)
        bl.addWidget(self.btn_backup)
        row.addWidget(b, 1)

        rcard = card()
        rl = QVBoxLayout(rcard)
        rl.setContentsMargins(18, 16, 18, 16)
        rl.addWidget(label("Wiederherstellen", "h2"))
        rl.addWidget(label("Spielt ein FlipKit-Backup (ZIP) zurück auf den Flipper. "
                           "Vorhandene Dateien mit gleichem Namen werden überschrieben.", "muted", wrap=True))
        b_zip = button("ZIP-Datei wählen …")
        b_zip.clicked.connect(self._pick_restore_zip)
        rl.addWidget(b_zip)
        self.restore_info = label("Keine Datei gewählt", "muted", wrap=True)
        rl.addWidget(self.restore_info)
        rl.addStretch(1)
        self.btn_restore = button("↺  Wiederherstellen", "primary")
        self.btn_restore.clicked.connect(self._do_restore)
        self.btn_restore.setEnabled(False)
        rl.addWidget(self.btn_restore)
        row.addWidget(rcard, 1)
        v.addLayout(row, 1)

        self.backup_label = label("", "muted")
        v.addWidget(self.backup_label)
        self.backup_progress = QProgressBar()
        self.backup_progress.setRange(0, 1000)
        v.addWidget(self.backup_progress)
        self.restore_zip = ""
        self._action_buttons += [self.btn_backup, self.b_backup_reload]
        return w

    # ---- Protokoll ----------------------------------------------------- #
    def _page_log(self) -> QWidget:
        w, v = self._page("Protokoll", "Alle Meldungen von FlipKit, dem Flipper und uFBT.")
        c = card()
        cl = QVBoxLayout(c)
        cl.setContentsMargins(4, 4, 4, 4)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setFont(mono_font(9))
        self.log_view.setMaximumBlockCount(5000)
        self.log_view.setStyleSheet("border:none; background:#0e0f12; color:#c8ccd4; padding:10px;")
        cl.addWidget(self.log_view)
        v.addWidget(c, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        b_copy = button("Kopieren")
        b_copy.clicked.connect(lambda: QApplication.clipboard().setText(self.log_view.toPlainText()))
        b_clear = button("Leeren")
        b_clear.clicked.connect(self.log_view.clear)
        row.addWidget(b_copy)
        row.addWidget(b_clear)
        v.addLayout(row)
        return w

    # ================================================================== #
    # Allgemein
    # ================================================================== #
    def _shortcuts(self) -> None:
        for i in range(len(self.PAGES)):
            QShortcut(QKeySequence("Ctrl+%d" % (i + 1)), self, activated=lambda i=i: self.nav.setCurrentRow(i))
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self._save_ducky_local)
        QShortcut(QKeySequence("Ctrl+U"), self, activated=self._shortcut_upload)
        QShortcut(QKeySequence("F5"), self, activated=self._sim_toggle)

    def _shortcut_upload(self) -> None:
        idx = self.stack.currentIndex()
        if idx == P_BADUSB:
            self._upload_ducky()
        elif idx == P_FILES:
            self._do_upload()

    def _restore(self) -> None:
        geo = self.settings.value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        draft = self.settings.value("ducky_draft", "")
        self.editor.setPlainText(draft or ducky.TEMPLATES["Kommentierte Vorlage"])
        self._ducky_check()
        app_dir = self.settings.value("app_dir", "")
        if app_dir and os.path.isdir(app_dir):
            self._set_app_dir(app_dir)

    def _go(self, idx: int) -> None:
        if self.stack.currentIndex() == P_SCREEN and idx != P_SCREEN:
            self._stop_screen()
        self.stack.setCurrentIndex(idx)
        if idx == P_FILES and self.connected and not self._busy:
            self._browse(self.remote_path)
        elif idx == P_SCREEN and self.connected:
            QTimer.singleShot(100, self._start_screen)
        elif idx == P_BACKUP and self.connected and not self._busy and self.backup_list.count() <= 1:
            self._backup_load()

    def log(self, text: str) -> None:
        self.log_view.appendPlainText(text)

    def notify(self, text: str, kind: str = "info") -> None:
        self.log({"ok": "✔ ", "err": "✖ ", "warn": "! "}.get(kind, "• ") + text)
        self.toast.show_msg(text, kind)

    def resizeEvent(self, e) -> None:  # noqa: N802
        super().resizeEvent(e)
        if hasattr(self, "toast") and self.toast.isVisible():
            self.toast.reposition()

    @property
    def connected(self) -> bool:
        return self.storage is not None and self.storage.is_open

    def _set_busy(self, busy: bool, msg: str = "") -> None:
        self._busy = busy
        for b in self._action_buttons:
            b.setEnabled(not busy)
        self.btn_connect.setEnabled(not busy)
        self.busy_bar.setVisible(busy)
        self.statusBar().showMessage(msg if busy else "")
        if not busy:
            self._update_conn_ui()

    def run_task(self, fn: Callable[[Task], object], on_done: Optional[Callable[[object], None]] = None,
                 msg: str = "Arbeite …", on_fail: Optional[Callable[[str], None]] = None,
                 on_progress: Optional[Callable[[int, int], None]] = None,
                 log: Optional[Callable[[str], None]] = None) -> bool:
        if self._busy:
            self.notify("Einen Moment – es läuft noch etwas.", "warn")
            return False
        self._set_busy(True, msg)
        task = Task(fn)
        self._task = task
        task.log.connect(log or self.log)
        if on_progress:
            task.progress.connect(on_progress)

        def ok(res: object) -> None:
            self._set_busy(False)
            if on_done:
                on_done(res)

        def bad(err: str) -> None:
            self._set_busy(False)
            if on_fail:
                on_fail(err)
            else:
                self.notify("Fehler: " + err, "err")

        task.done.connect(ok)
        task.fail.connect(bad)
        task.start()
        return True

    # ================================================================== #
    # Verbindung
    # ================================================================== #
    def refresh_ports(self) -> None:
        current = self.port_combo.currentData()
        self.port_combo.clear()
        ports = find_flipper_ports()
        for device, lbl in ports:
            self.port_combo.addItem(lbl, device)
        if not ports:
            self.port_combo.addItem("Kein Gerät gefunden", "")
        if current:
            i = self.port_combo.findData(current)
            if i >= 0:
                self.port_combo.setCurrentIndex(i)

    def _poll_ports(self) -> None:
        ports = find_flipper_ports()
        devices = [d for d, _ in ports]
        flippers = [d for d, lbl in ports if lbl.startswith("Flipper")]
        self._failed_ports &= set(devices)
        if self.connected and not self._busy and self.storage.portname not in devices:  # type: ignore[union-attr]
            self._do_disconnect(silent=True)
            self.notify("Flipper wurde abgezogen.", "warn")
        known = [self.port_combo.itemData(i) for i in range(self.port_combo.count())]
        if set(known) - {""} != set(devices) and not self.connected:
            self.refresh_ports()
        if not self.connected and not self._busy and self.chk_auto.isChecked():
            for d in flippers:
                if d not in self._failed_ports:
                    self._do_connect(d)
                    break

    def _update_conn_ui(self) -> None:
        c = self.connected
        self.home_dot.setStyleSheet("font-size: 40pt; color: %s;" % ("#2ecc71" if c else "#5c5f66"))
        if c:
            name = self.device_info.get("hardware_name") or "Flipper Zero"
            self.home_title.setText("%s ist verbunden" % name)
            self.home_sub.setText("Alles bereit. Wähle unten, was du tun möchtest.")
            self.btn_connect.setText("Trennen")
            self.btn_connect.setObjectName("danger")
            self.side_status.setText("<span style='color:#2ecc71'>●</span> %s" % name)
        else:
            self.home_title.setText("Kein Flipper verbunden")
            self.home_sub.setText("Flipper per USB-Datenkabel anschließen und entsperren. Er wird automatisch erkannt.")
            self.btn_connect.setText("Verbinden")
            self.btn_connect.setObjectName("primary")
            self.side_status.setText("<span style='color:#5c5f66'>●</span> Nicht verbunden")
            for val in self.info_vals.values():
                val.setText("—")
            self.sd_bar.hide()
        repolish(self.btn_connect)
        self.port_combo.setEnabled(not c)
        self.btn_refresh.setEnabled(not c)
        self.btn_screen.setEnabled(c)
        self.btn_restore.setEnabled(c and bool(self.restore_zip) and not self._busy)
        self._refresh_queue()
        if not c:
            for lst, text in ((self.remote_list, "Verbinde deinen Flipper, um seine Dateien zu sehen."),
                              (self.backup_list, "Verbinde deinen Flipper, um Ordner zu sehen.")):
                lst.clear()
                it = QListWidgetItem(text)
                it.setFlags(Qt.ItemFlag.NoItemFlags)
                lst.addItem(it)
            if self._screen is None:
                self.screen_view.clear("Verbinde deinen Flipper, um seinen Bildschirm zu sehen.")

    def _toggle_connect(self) -> None:
        if self.connected:
            self._do_disconnect()
        else:
            port = self.port_combo.currentData()
            if not port:
                self.notify("Kein Flipper gefunden – ist er eingesteckt?", "warn")
                return
            self._failed_ports.discard(port)
            self._do_connect(port)

    def _do_connect(self, port: str) -> None:
        def fn(task: Task) -> object:
            task.log.emit("Verbinde mit %s …" % port)
            st = FlipperStorage(port)
            st.open()
            info = st.device_info()
            try:
                sd = st._run('storage info /ext', idle=2.0)
            except Exception:  # noqa: BLE001
                sd = ""
            return st, info, sd

        def done(res: object) -> None:
            st, info, sd = res  # type: ignore[misc]
            self.storage = st
            self.device_info = parse_info(info)
            d = self.device_info
            self.info_vals["name"].setText(d.get("hardware_name", "—"))
            fw = d.get("firmware_version", "—")
            fork = d.get("firmware_origin_fork")
            self.info_vals["fw"].setText(fw + (" (%s)" % fork if fork else ""))
            self.info_vals["hw"].setText(d.get("hardware_ver", d.get("hardware_model", "—")))
            self.info_vals["port"].setText(port)
            m = re.search(r"(\d+)\s*KiB total,\s*(\d+)\s*KiB free", sd)
            if m:
                total, free = int(m.group(1)) * 1024, int(m.group(2)) * 1024
                self.info_vals["sd"].setText("%s frei von %s" % (human(free), human(total)))
                self.sd_bar.setValue(int((total - free) * 1000 / max(total, 1)))
                self.sd_bar.show()
            elif "not" in sd.lower() or "error" in sd.lower():
                self.info_vals["sd"].setText("keine SD-Karte?")
            self._update_conn_ui()
            self.notify("Verbunden mit %s" % d.get("hardware_name", "Flipper"), "ok")
            idx = self.stack.currentIndex()
            if idx == P_FILES:
                self._browse(self.remote_path)
            elif idx == P_SCREEN:
                self._start_screen()
            elif idx == P_BACKUP:
                self._backup_load()

        def fail(err: str) -> None:
            self._failed_ports.add(port)
            msg = err
            if "Permission" in err or "Errno 13" in err:
                msg = "Kein Zugriff auf %s – 'sudo usermod -aG uucp $USER' ausführen und neu anmelden." % port
            elif "busy" in err.lower() or "Errno 16" in err:
                msg = "Port ist belegt – ist qFlipper noch offen?"
            self.notify(msg, "err")

        self.run_task(fn, done, "Verbinde …", fail)

    def _do_disconnect(self, silent: bool = False) -> None:
        self._stop_screen(wait=True)
        if self.storage is not None:
            try:
                self.storage.close()
            except Exception:  # noqa: BLE001
                pass
        self.storage = None
        self.device_info = {}
        self._update_conn_ui()
        if not silent:
            self.notify("Verbindung getrennt.")
            self._failed_ports |= {self.port_combo.currentData()}

    def _need_conn(self) -> bool:
        if not self.connected:
            self.notify("Bitte zuerst den Flipper verbinden.", "warn")
            return False
        return True

    # ================================================================== #
    # Dateien
    # ================================================================== #
    def _queue_add(self, files: List[str]) -> None:
        for f in files:
            if f not in self.queue:
                self.queue.append(f)
        self._refresh_queue()

    def _queue_remove(self) -> None:
        rows = sorted({self.queue_list.row(i) for i in self.queue_list.selectedItems()}, reverse=True)
        for r in rows:
            del self.queue[r]
        self._refresh_queue()

    def _queue_clear(self) -> None:
        self.queue.clear()
        self._refresh_queue()

    def _refresh_queue(self) -> None:
        if not hasattr(self, "queue_list"):
            return
        self.queue_list.clear()
        total = 0
        for f in self.queue:
            size = os.path.getsize(f) if os.path.exists(f) else 0
            total += size
            it = QListWidgetItem("📄  %s    %s" % (os.path.basename(f), human(size)))
            it.setToolTip(f)
            self.queue_list.addItem(it)
        n = len(self.queue)
        self.queue_info.setText("Keine Dateien" if not n else "%d Datei(en) · %s" % (n, human(total)))
        self.btn_upload.setText("Hochladen nach %s" % self.remote_path if n else "Hochladen")
        self.btn_upload.setEnabled(bool(n) and self.connected and not self._busy)

    def _browse(self, path: str) -> None:
        path = "/" + path.strip().strip("/")
        if path == "/":
            path = "/ext"
        self.remote_path = path
        self.path_edit.setText(path)
        self.settings.setValue("remote_path", path)
        self._refresh_queue()
        if not self.connected:
            return
        storage = self.storage

        def done(entries: object) -> None:
            self.remote_list.clear()
            items = sorted(entries, key=lambda e: (e[0] != "D", e[1].lower()))  # type: ignore[arg-type]
            if not items:
                it = QListWidgetItem("(leer – oder Ordner existiert noch nicht; wird beim Hochladen angelegt)")
                it.setFlags(Qt.ItemFlag.NoItemFlags)
                self.remote_list.addItem(it)
            for typ, name, size in items:
                txt = ("📁  %s" % name) if typ == "D" else ("📄  %s    %s" % (name, human(size or 0)))
                it = QListWidgetItem(txt)
                it.setData(Qt.ItemDataRole.UserRole, (typ, name, size or 0))
                self.remote_list.addItem(it)

        self.run_task(lambda t: storage.list_dir(path), done, "Lese %s …" % path)  # type: ignore[union-attr]

    def _browse_up(self) -> None:
        self._browse(self.remote_path.rsplit("/", 1)[0] or "/ext")

    def _remote_open(self, item: QListWidgetItem) -> None:
        data = item.data(Qt.ItemDataRole.UserRole)
        if data and data[0] == "D":
            self._browse(self.remote_path.rstrip("/") + "/" + data[1])

    def _remote_selected(self) -> list:
        return [i.data(Qt.ItemDataRole.UserRole) for i in self.remote_list.selectedItems()
                if i.data(Qt.ItemDataRole.UserRole)]

    def _remote_mkdir(self) -> None:
        if not self._need_conn():
            return
        name, ok = QInputDialog.getText(self, "Neuer Ordner", "Name des Ordners:")
        if not ok or not name.strip():
            return
        path = self.remote_path.rstrip("/") + "/" + name.strip().strip("/")
        storage = self.storage
        self.run_task(lambda t: storage.ensure_dir(path),  # type: ignore[union-attr]
                      lambda _r: (self.notify("Ordner angelegt", "ok"), self._browse(self.remote_path)))

    def _remote_delete(self) -> None:
        if not self._need_conn():
            return
        sel = self._remote_selected()
        if not sel:
            self.notify("Wähle rechts zuerst etwas aus.", "warn")
            return
        names = ", ".join(s[1] for s in sel[:5]) + (" …" if len(sel) > 5 else "")
        if QMessageBox.question(self, "Löschen?", "Wirklich vom Flipper löschen?\n\n%s" % names) \
                != QMessageBox.StandardButton.Yes:
            return
        storage = self.storage
        base = self.remote_path.rstrip("/")

        def fn(task: Task) -> object:
            for typ, name, _s in sel:
                storage._run('storage remove "%s/%s"' % (base, name))  # type: ignore[union-attr]
            return len(sel)

        self.run_task(fn, lambda n: (self.notify("%d Eintrag/Einträge gelöscht" % n, "ok"),
                                     self._browse(self.remote_path)))

    def _remote_download(self) -> None:
        if not self._need_conn():
            return
        sel = self._remote_selected()
        if not sel:
            self.notify("Markiere rechts Dateien oder Ordner zum Herunterladen.", "warn")
            return
        target = QFileDialog.getExistingDirectory(self, "Wohin speichern?",
                                                  self.settings.value("download_dir", os.path.expanduser("~")))
        if not target:
            return
        self.settings.setValue("download_dir", target)
        storage = self.storage
        base = self.remote_path.rstrip("/")

        def fn(task: Task) -> object:
            files = []  # (remote, local, size)
            for typ, name, size in sel:
                if typ == "D":
                    task.log.emit("Durchsuche %s/%s …" % (base, name))
                    for rp, sz in storage.walk(base + "/" + name):  # type: ignore[union-attr]
                        rel = rp[len(base) + 1:]
                        files.append((rp, os.path.join(target, *rel.split("/")), sz))
                else:
                    files.append((base + "/" + name, os.path.join(target, name), size))
            total = sum(f[2] for f in files) or 1
            done_b = 0
            for i, (rp, lp, sz) in enumerate(files, 1):
                task.progress.emit(-i, len(files))
                data = storage.read_file(rp, progress=lambda s, t, b=done_b: task.progress.emit(b + s, total))  # type: ignore[union-attr]
                os.makedirs(os.path.dirname(lp), exist_ok=True)
                with open(lp, "wb") as fh:
                    fh.write(data)
                done_b += sz
            return len(files)

        def prog(sent: int, tot: int) -> None:
            if sent < 0:
                self.upload_label.setText("Lade herunter: Datei %d von %d" % (-sent, tot))
            else:
                self.upload_progress.setValue(int(sent * 1000 / max(tot, 1)))

        def done(n: object) -> None:
            self.upload_progress.setValue(1000)
            self.upload_label.setText("Heruntergeladen ✓")
            self.notify("%d Datei(en) gespeichert in %s" % (n, target), "ok")

        self.run_task(fn, done, "Lade herunter …", on_progress=prog)

    def _do_upload(self) -> None:
        if not self._need_conn() or not self.queue:
            return
        files = list(self.queue)
        dest = self.remote_path
        storage = self.storage
        total = sum(os.path.getsize(f) for f in files if os.path.exists(f)) or 1

        def fn(task: Task) -> object:
            base = 0
            for i, lp in enumerate(files, 1):
                rp = dest.rstrip("/") + "/" + os.path.basename(lp)
                task.log.emit("Lade %s → %s" % (os.path.basename(lp), rp))
                task.progress.emit(-i, len(files))
                storage.send_file(lp, rp, progress=lambda s, t, b=base: task.progress.emit(b + s, total))  # type: ignore[union-attr]
                base += os.path.getsize(lp)
            return len(files)

        def prog(sent: int, tot: int) -> None:
            if sent < 0:
                self.upload_label.setText("Datei %d von %d: %s" % (-sent, tot, os.path.basename(files[-sent - 1])))
            else:
                self.upload_progress.setValue(int(sent * 1000 / max(tot, 1)))

        def done(n: object) -> None:
            self.upload_progress.setValue(1000)
            self.upload_label.setText("Fertig ✓")
            self.queue.clear()
            self._refresh_queue()
            self.notify("%d Datei(en) hochgeladen" % n, "ok")
            self._browse(dest)

        self.run_task(fn, done, "Lade hoch …", on_progress=prog)

    # ================================================================== #
    # Live-Bildschirm
    # ================================================================== #
    def _toggle_screen(self) -> None:
        if self._screen is not None:
            self._stop_screen()
        else:
            self._start_screen()

    def _start_screen(self) -> None:
        if self._screen is not None or not self.connected:
            return
        if self._busy:
            QTimer.singleShot(500, lambda: self.stack.currentIndex() == P_SCREEN and self._start_screen())
            return
        self._set_busy(True, "Live-Bildschirm läuft")
        self._frames = 0
        self._fps_t = time.time()
        th = ScreenThread(self.storage)  # type: ignore[arg-type]
        th.frame.connect(self._on_frame)
        th.fail.connect(self._on_screen_fail)
        th.finished.connect(self._on_screen_finished)
        self._screen = th
        self.screen_view.clear("Verbinde mit dem Bildschirm …")
        self.btn_screen.setText("■  Stoppen")
        self.btn_screen.setObjectName("danger")
        repolish(self.btn_screen)
        th.start()
        self.screen_view.setFocus()

    def _stop_screen(self, wait: bool = False) -> None:
        th = self._screen
        if th is None:
            return
        th.running = False
        if wait:
            th.wait(3000)

    def _on_frame(self, data: bytes, orientation: int) -> None:
        self.screen_view.set_frame(data, orientation)
        self._frames += 1
        now = time.time()
        if now - self._fps_t >= 1.0:
            self.screen_info.setText("Live · %d Bilder/s" % round(self._frames / (now - self._fps_t)))
            self._frames = 0
            self._fps_t = now

    def _on_screen_fail(self, err: str) -> None:
        self.notify("Bildschirm: %s" % err, "err")
        self._screen_failed = True

    def _on_screen_finished(self) -> None:
        self._screen = None
        self.btn_screen.setText("▶  Starten")
        self.btn_screen.setObjectName("primary")
        repolish(self.btn_screen)
        self.screen_info.setText("Gestoppt")
        self._set_busy(False)
        if getattr(self, "_screen_failed", False):
            self._screen_failed = False
            self._do_disconnect(silent=True)
            return
        if self.stack.currentIndex() == P_FILES:
            self._browse(self.remote_path)

    def _screen_key(self, key: int, pressed: bool) -> None:
        th = self._screen
        if th is None:
            if pressed:
                self.notify("Starte zuerst den Live-Bildschirm.", "warn")
            return
        if pressed:
            self._press_t[key] = time.time()
            th.inputs.put((key, TYPE_PRESS))
        else:
            dt = time.time() - self._press_t.pop(key, time.time())
            th.inputs.put((key, TYPE_LONG if dt >= 0.5 else TYPE_SHORT))
            th.inputs.put((key, TYPE_RELEASE))

    def _screenshot(self) -> None:
        img = self.screen_view.scaled_image(4)
        if img is None:
            self.notify("Noch kein Bild vorhanden.", "warn")
            return
        name = "flipper_%s.png" % datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        path, _ = QFileDialog.getSaveFileName(self, "Screenshot speichern",
                                              os.path.join(os.path.expanduser("~"), name), "PNG (*.png)")
        if path:
            img.save(path)
            self.notify("Screenshot gespeichert", "ok")

    def _screenshot_copy(self) -> None:
        img = self.screen_view.scaled_image(4)
        if img is None:
            self.notify("Noch kein Bild vorhanden.", "warn")
            return
        QApplication.clipboard().setImage(img)
        self.notify("Screenshot in der Zwischenablage", "ok")

    # ================================================================== #
    # BadUSB
    # ================================================================== #
    def _fill_templates(self) -> None:
        self.template_combo.clear()
        for name in ducky.TEMPLATES:
            self.template_combo.addItem(name, ("builtin", name))
        for name in ducky.list_user_templates():
            self.template_combo.addItem("★ " + name, ("user", name))

    def _ducky_check(self) -> None:
        text = self.editor.toPlainText()
        issues = ducky.check(text)
        self.editor.set_issues(issues)
        errs = [i for i in issues if i.level == "error"]
        warns = [i for i in issues if i.level == "warn"]
        steps = ducky.simulate(text)
        secs = ducky.total_ms(steps) / 1000
        lines = len([l for l in text.splitlines() if l.strip() and not l.strip().upper().startswith("REM")])
        if errs:
            self.ducky_status.setText("<span style='color:#ff6b6b'>● %d Fehler</span>%s · %d Befehle · ca. %.1f s"
                                      % (len(errs), ", %d Hinweis(e)" % len(warns) if warns else "", lines, secs))
        elif warns:
            self.ducky_status.setText("<span style='color:#f0c674'>● %d Hinweis(e)</span> · %d Befehle · ca. %.1f s"
                                      % (len(warns), lines, secs))
        else:
            self.ducky_status.setText("<span style='color:#2ecc71'>●</span> Keine Fehler · %d Befehle · Laufzeit ca. %.1f s"
                                      % (lines, secs))
        self.problem_list.clear()
        for i in issues:
            it = QListWidgetItem("%s  Zeile %d\n%s" % ("✖" if i.level == "error" else "!", i.line, i.message))
            it.setForeground(QColor("#ff8a8a" if i.level == "error" else "#f0c674"))
            it.setData(Qt.ItemDataRole.UserRole, i.line)
            self.problem_list.addItem(it)
        if not issues:
            it = QListWidgetItem("✓  Keine Probleme gefunden")
            it.setForeground(QColor("#2ecc71"))
            self.problem_list.addItem(it)
        self.side_tabs.setTabText(2, "Probleme (%d)" % len(issues) if issues else "Probleme")
        if not self._sim_running:
            self._sim_render_list(steps)
        self.settings.setValue("ducky_draft", text)

    def _filter_cmds(self, text: str) -> None:
        q = text.strip().lower()
        aliases = {"pause": "delay", "warte": "delay", "warten": "delay", "strg": "ctrl", "text": "string",
                   "tippen": "string", "windows": "gui", "eingabe": "enter", "kommentar": "rem",
                   "lauter": "volume_up", "leiser": "volume_down", "halten": "hold", "umlaut": "altstring"}
        q = aliases.get(q, q)
        for i in range(self.cmd_list.count()):
            it = self.cmd_list.item(i)
            if it.data(Qt.ItemDataRole.UserRole + 1) == "header":
                it.setHidden(bool(q))
            else:
                hay = (it.text() + " " + (it.data(Qt.ItemDataRole.UserRole + 2) or "")).lower()
                it.setHidden(bool(q) and q not in hay)

    def _cmd_activate(self, item: QListWidgetItem) -> None:
        text = item.data(Qt.ItemDataRole.UserRole)
        if text:
            self.editor.insert_line(text)

    def _load_template(self) -> None:
        data = self.template_combo.currentData()
        if not data:
            return
        kind, name = data
        content = ducky.TEMPLATES.get(name, "") if kind == "builtin" else ducky.list_user_templates().get(name, "")
        if self.editor.toPlainText().strip() and QMessageBox.question(
                self, "Vorlage übernehmen", "Aktuellen Inhalt durch „%s“ ersetzen?" % name) \
                != QMessageBox.StandardButton.Yes:
            return
        self.editor.setPlainText(content)

    def _save_as_template(self) -> None:
        name, ok = QInputDialog.getText(self, "Als Vorlage speichern", "Name der Vorlage:",
                                        text=self.badusb_name.text())
        if ok and name.strip():
            ducky.save_user_template(name.strip(), self.editor.toPlainText())
            self._fill_templates()
            i = self.template_combo.findData(("user", ducky._safe(name.strip())))
            if i >= 0:
                self.template_combo.setCurrentIndex(i)
            self.notify("Vorlage „%s“ gespeichert" % name.strip(), "ok")

    def _delete_template(self) -> None:
        data = self.template_combo.currentData()
        if not data or data[0] != "user":
            self.notify("Wähle oben eine eigene Vorlage (★) aus.", "warn")
            return
        if QMessageBox.question(self, "Vorlage löschen", "Vorlage „%s“ löschen?" % data[1]) \
                == QMessageBox.StandardButton.Yes:
            ducky.delete_user_template(data[1])
            self._fill_templates()
            self.notify("Vorlage gelöscht", "ok")

    def _open_ducky(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Skript öffnen", "", "Text (*.txt);;Alle Dateien (*)")
        if path:
            with open(path, encoding="utf-8", errors="replace") as fh:
                self.editor.setPlainText(fh.read())
            self.badusb_name.setText(os.path.splitext(os.path.basename(path))[0])

    def _open_ducky_flipper(self) -> None:
        if not self._need_conn():
            return
        storage = self.storage

        def listed(entries: object) -> None:
            names = sorted(n for t, n, _s in entries if t == "F" and n.lower().endswith(".txt"))  # type: ignore[union-attr]
            if not names:
                self.notify("Keine Skripte in /ext/badusb gefunden.", "warn")
                return
            name, ok = QInputDialog.getItem(self, "Skript vom Flipper öffnen", "Skript:", names, 0, False)
            if not ok:
                return
            path = ducky.BADUSB_DIR + "/" + name

            def loaded(data: object) -> None:
                self.editor.setPlainText(data.decode("utf-8", "replace"))  # type: ignore[union-attr]
                self.badusb_name.setText(os.path.splitext(name)[0])
                self.notify("Geöffnet: %s" % name, "ok")

            self.run_task(lambda t: storage.read_file(path), loaded, "Lade Skript …")  # type: ignore[union-attr]

        self.run_task(lambda t: storage.list_dir(ducky.BADUSB_DIR), listed, "Lese /ext/badusb …")  # type: ignore[union-attr]

    def _check_layouts(self) -> None:
        if not self._need_conn():
            return
        storage = self.storage

        def done(entries: object) -> None:
            names = sorted(n[:-3] for t, n, _s in entries if n.endswith(".kl"))  # type: ignore[union-attr]
            if names:
                has_de = "de-DE" in names
                msg = ("Auf deinem Flipper liegen %d Tastaturlayouts:\n\n%s\n\n" % (len(names), ", ".join(names)))
                msg += ("✓ Deutsch (de-DE) ist vorhanden.\n\n" if has_de else "")
                msg += ("So stellst du es ein: Auf dem Flipper die Bad-USB-App öffnen, dein Skript wählen, "
                        "dann über ⚙ Config → Keyboard Layout das Layout des Zielrechners wählen "
                        "(für deutsche Tastaturen: de-DE).\n\nTipp: Mit ALTSTRING tippst du Text "
                        "unabhängig vom Layout (Windows).")
            else:
                msg = ("Im Ordner %s wurden keine Layouts gefunden. Die Layouts kommen mit der Firmware – "
                       "ein Firmware-Update über qFlipper stellt sie wieder her." % ducky.LAYOUT_DIR)
            QMessageBox.information(self, "Tastaturlayouts", msg)

        self.run_task(lambda t: storage.list_dir(ducky.LAYOUT_DIR), done, "Lese Layouts …")  # type: ignore[union-attr]

    def _ducky_name(self) -> str:
        n = self.badusb_name.text().strip() or "mein_skript"
        n = re.sub(r"[^\w\-. ]", "_", n)
        self.settings.setValue("badusb_name", n)
        return n if n.lower().endswith(".txt") else n + ".txt"

    def _save_ducky_local(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Skript speichern", self._ducky_name(), "Text (*.txt)")
        if path:
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(self.editor.toPlainText())
            self.notify("Gespeichert: %s" % os.path.basename(path), "ok")

    def _upload_ducky(self) -> None:
        if not self._need_conn():
            return
        errs = [i for i in ducky.check(self.editor.toPlainText()) if i.level == "error"]
        if errs and QMessageBox.question(
                self, "Skript hat Fehler",
                "Das Skript hat %d Fehler (z. B. Zeile %d: %s).\n\nTrotzdem hochladen?"
                % (len(errs), errs[0].line, errs[0].message)) != QMessageBox.StandardButton.Yes:
            self.side_tabs.setCurrentIndex(2)
            return
        remote = ducky.badusb_remote_path(self._ducky_name())
        content = self.editor.toPlainText().encode("utf-8")
        storage = self.storage
        self.run_task(lambda t: storage.send_bytes(content, remote) or remote,  # type: ignore[union-attr]
                      lambda r: self.notify("Auf Flipper: %s" % r, "ok"), "Lade Skript hoch …")

    # ---- Testlauf ------------------------------------------------------ #
    def _sim_render_list(self, steps: List[ducky.Step]) -> None:
        self._sim_steps = steps
        self.sim_list.clear()
        icons = {"wait": "⏱", "type": "✎", "key": "⌨", "info": "ℹ"}
        for s in steps:
            dur = "" if not s.ms else ("  · %.1f s" % (s.ms / 1000) if s.ms >= 100 else "  · %d ms" % s.ms)
            it = QListWidgetItem("%s  %s%s" % (icons.get(s.kind, "•"), s.label, dur))
            it.setData(Qt.ItemDataRole.UserRole, s.line)
            if s.kind == "info":
                it.setForeground(QColor("#8b8f98"))
            self.sim_list.addItem(it)
        self.sim_summary.setText("%d Schritte · Laufzeit ca. %.1f s (Schätzung)" % (len(steps), ducky.total_ms(steps) / 1000))

    def _sim_toggle(self) -> None:
        if self._sim_running:
            self._sim_stop()
            return
        self.side_tabs.setCurrentIndex(3)
        self._sim_render_list(ducky.simulate(self.editor.toPlainText()))
        self.sim_preview.clear()
        if not self._sim_steps:
            return
        if self.sim_speed.currentIndex() == 3:
            for s in self._sim_steps:
                self._sim_apply(s)
            self.notify("Testlauf fertig", "ok")
            return
        self._sim_i = 0
        self._sim_running = True
        self.btn_sim.setText("■  Stopp")
        self._sim_timer.start(50)

    def _sim_apply(self, s: ducky.Step) -> None:
        cur = self.sim_preview.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        if s.key == "⌫":
            cur.deletePreviousChar()
        elif s.key:
            cur.insertText("⟨%s⟩" % s.key)
        if s.typed:
            cur.insertText(s.typed)
        self.sim_preview.setTextCursor(cur)
        self.sim_preview.ensureCursorVisible()

    def _sim_step(self) -> None:
        if self._sim_i >= len(self._sim_steps):
            self._sim_stop()
            self.notify("Testlauf fertig", "ok")
            return
        s = self._sim_steps[self._sim_i]
        self.sim_list.setCurrentRow(self._sim_i)
        self.editor.set_play_line(s.line)
        self._sim_apply(s)
        self._sim_i += 1
        factor = {0: 1, 1: 2, 2: 5}.get(self.sim_speed.currentIndex(), 2)
        self._sim_timer.start(int(min(max(s.ms / factor, 60), 3000)))

    def _sim_stop(self) -> None:
        self._sim_timer.stop()
        self._sim_running = False
        self._sim_i = 0
        self.btn_sim.setText("▶  Testlauf")
        self.editor.set_play_line(None)

    # ================================================================== #
    # Apps bauen
    # ================================================================== #
    def _blog(self, text: str) -> None:
        self.build_console.appendPlainText(text)
        self.log(text)

    def _refresh_ufbt_status(self) -> None:
        if builder.ufbt_available():
            self.ufbt_status.setText("<span style='color:#2ecc71'>● uFBT ist installiert</span>")
            self.btn_install_ufbt.setText("uFBT neu installieren")
        else:
            self.ufbt_status.setText("<span style='color:#ff6b6b'>● uFBT fehlt</span><br>"
                                     "<span style='color:#8b8f98'>Einmal installieren – dauert ~1 Minute.</span>")
            self.btn_install_ufbt.setText("uFBT installieren")

    def _set_app_dir(self, d: str) -> None:
        self.app_dir = d
        self.settings.setValue("app_dir", d)
        ok = builder.is_app_dir(d)
        self.app_dir_label.setText(
            "<b style='color:#fff'>%s</b><br><span style='color:%s'>%s</span>"
            % (os.path.basename(d) or d, "#2ecc71" if ok else "#ff6b6b",
               "application.fam gefunden ✓" if ok else "keine application.fam in diesem Ordner"))
        self.app_dir_label.setToolTip(d)

    def _pick_app_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "App-Ordner wählen", self.app_dir)
        if d:
            self._set_app_dir(d)

    def _install_ufbt(self) -> None:
        self.build_console.clear()
        self.run_task(lambda t: builder.install_ufbt(t.log.emit),
                      lambda rc: (self._refresh_ufbt_status(),
                                  self.notify("uFBT installiert", "ok") if rc == 0
                                  else self.notify("Installation fehlgeschlagen – siehe Ausgabe", "err")),
                      "Installiere uFBT …", log=self._blog)

    def _update_sdk(self) -> None:
        self.build_console.clear()
        self.run_task(lambda t: builder.update_sdk(t.log.emit),
                      lambda rc: self.notify("SDK aktuell", "ok") if rc == 0 else self.notify("SDK-Update fehlgeschlagen", "err"),
                      "Lade SDK …", log=self._blog)

    def _create_app(self) -> None:
        app_id, ok = QInputDialog.getText(self, "Neue App", "App-ID (nur Kleinbuchstaben, Zahlen, _):", text="meine_app")
        if not ok:
            return
        app_id = re.sub(r"[^a-z0-9_]", "_", app_id.strip().lower()) or "meine_app"
        parent = QFileDialog.getExistingDirectory(self, "Wo soll der App-Ordner angelegt werden?", os.path.expanduser("~"))
        if not parent:
            return
        target = os.path.join(parent, app_id)
        os.makedirs(target, exist_ok=True)
        self.build_console.clear()

        def done(rc: object) -> None:
            if rc == 0:
                self._set_app_dir(target)
                self.notify("App „%s“ erstellt" % app_id, "ok")
            else:
                self.notify("Erstellen fehlgeschlagen – siehe Ausgabe", "err")

        self.run_task(lambda t: builder.create_app(target, app_id, t.log.emit), done,
                      "Erstelle App …", log=self._blog)

    def _run_build(self, launch: bool) -> None:
        d = self.app_dir
        if not d or not os.path.isdir(d):
            self.notify("Wähle zuerst einen App-Ordner (Schritt ②).", "warn")
            return
        if not builder.ufbt_available():
            self.notify("uFBT fehlt – erst Schritt ① ausführen.", "warn")
            return
        if launch and self.connected:
            self._do_disconnect(silent=True)  # uFBT braucht den Port selbst
            self._failed_ports.clear()
        self.build_console.clear()
        self.fap_label.setText("")
        self.btn_open_dist.hide()

        def fn(task: Task) -> object:
            rc = builder.launch(d, task.log.emit) if launch else builder.build(d, task.log.emit)
            return rc, builder.find_faps(d)

        def done(res: object) -> None:
            rc, faps = res  # type: ignore[misc]
            if rc == 0:
                if faps:
                    self.fap_label.setText("✓ %s" % faps[0])
                    self.btn_open_dist.show()
                self.notify("App gestartet 🎉" if launch else "Build erfolgreich", "ok")
            else:
                self.notify("Build fehlgeschlagen – siehe Ausgabe", "err")

        self.run_task(fn, done, "Baue App …", log=self._blog)

    def _open_dist(self) -> None:
        path = self.fap_label.text().lstrip("✓ ").strip()
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))

    # ================================================================== #
    # Backup
    # ================================================================== #
    def _backup_load(self) -> None:
        if not self.connected:
            return
        storage = self.storage
        checked = set(self.settings.value("backup_dirs", [], type=list) or [])

        def done(entries: object) -> None:
            self.backup_list.clear()
            for typ, name, size in sorted(entries, key=lambda e: (e[0] != "D", e[1].lower())):  # type: ignore[arg-type]
                it = QListWidgetItem(("📁  " if typ == "D" else "📄  ") + name)
                it.setData(Qt.ItemDataRole.UserRole, (typ, name))
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                default = name not in ("apps", "update", "apps_data", ".Trash") if not checked else name in checked
                it.setCheckState(Qt.CheckState.Checked if default else Qt.CheckState.Unchecked)
                self.backup_list.addItem(it)

        self.run_task(lambda t: storage.list_dir("/ext"), done, "Lese SD-Karte …")  # type: ignore[union-attr]

    def _backup_check_all(self, on: bool) -> None:
        for i in range(self.backup_list.count()):
            it = self.backup_list.item(i)
            if it.data(Qt.ItemDataRole.UserRole):
                it.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)

    def _do_backup(self) -> None:
        if not self._need_conn():
            return
        sel = []
        for i in range(self.backup_list.count()):
            it = self.backup_list.item(i)
            if it.data(Qt.ItemDataRole.UserRole) and it.checkState() == Qt.CheckState.Checked:
                sel.append(it.data(Qt.ItemDataRole.UserRole))
        if not sel:
            self.notify("Wähle mindestens einen Ordner aus.", "warn")
            return
        self.settings.setValue("backup_dirs", [n for _t, n in sel])
        name = "flipper_backup_%s_%s.zip" % (
            re.sub(r"\W", "", self.device_info.get("hardware_name", "flipper")) or "flipper",
            datetime.datetime.now().strftime("%Y-%m-%d_%H-%M"))
        path, _ = QFileDialog.getSaveFileName(self, "Backup speichern",
                                              os.path.join(os.path.expanduser("~"), name), "ZIP (*.zip)")
        if not path:
            return
        storage = self.storage
        dev = dict(self.device_info)

        def fn(task: Task) -> object:
            files = []
            for typ, n in sel:
                full = "/ext/" + n
                task.log.emit("Durchsuche %s …" % full)
                task.progress.emit(-1, 0)
                if typ == "D":
                    files += storage.walk(full)  # type: ignore[union-attr]
                else:
                    files.append((full, 0))
            total = sum(s for _p, s in files) or 1
            done_b = 0
            failed = []
            t0 = time.time()
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
                for i, (rp, sz) in enumerate(files, 1):
                    task.progress.emit(-2 - i, len(files))
                    try:
                        data = storage.read_file(rp, progress=lambda s, t, b=done_b: task.progress.emit(b + s, total))  # type: ignore[union-attr]
                        zf.writestr(rp.lstrip("/"), data)
                    except Exception as exc:  # noqa: BLE001
                        failed.append(rp)
                        task.log.emit("Übersprungen: %s (%s)" % (rp, exc))
                    done_b += sz
                zf.writestr("flipkit_backup.json", json.dumps({
                    "created": datetime.datetime.now().isoformat(timespec="seconds"),
                    "device": dev.get("hardware_name"), "firmware": dev.get("firmware_version"),
                    "files": len(files) - len(failed), "folders": [n for _t, n in sel]}, indent=2))
            return len(files) - len(failed), failed, time.time() - t0

        def prog(a: int, b: int) -> None:
            if a == -1:
                self.backup_label.setText("Durchsuche Ordner …")
                self.backup_progress.setRange(0, 0)
            elif a < -1:
                self.backup_progress.setRange(0, 1000)
                self.backup_label.setText("Sichere Datei %d von %d …" % (-a - 2, b))
            else:
                self.backup_progress.setValue(int(a * 1000 / max(b, 1)))

        def done(res: object) -> None:
            n, failed, secs = res  # type: ignore[misc]
            self.backup_progress.setRange(0, 1000)
            self.backup_progress.setValue(1000)
            self.backup_label.setText("Backup fertig: %d Dateien in %d s → %s" % (n, secs, path))
            if failed:
                self.notify("Backup fertig, %d Datei(en) übersprungen (siehe Protokoll)" % len(failed), "warn")
            else:
                self.notify("Backup fertig: %d Dateien" % n, "ok")

        self.run_task(fn, done, "Erstelle Backup …", on_progress=prog)

    def _pick_restore_zip(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Backup wählen", os.path.expanduser("~"), "ZIP (*.zip)")
        if not path:
            return
        try:
            with zipfile.ZipFile(path) as zf:
                entries = [i for i in zf.infolist() if i.filename.startswith("ext/") and not i.is_dir()]
                meta = {}
                if "flipkit_backup.json" in zf.namelist():
                    meta = json.loads(zf.read("flipkit_backup.json"))
        except (zipfile.BadZipFile, OSError, ValueError) as exc:
            self.notify("Keine gültige ZIP-Datei: %s" % exc, "err")
            return
        if not entries:
            self.notify("Im ZIP liegen keine Flipper-Dateien (Ordner 'ext/').", "err")
            return
        self.restore_zip = path
        size = sum(i.file_size for i in entries)
        txt = "<b style='color:#fff'>%s</b><br>%d Dateien · %s" % (os.path.basename(path), len(entries), human(size))
        if meta:
            txt += "<br>Von %s, erstellt %s" % (meta.get("device") or "?", (meta.get("created") or "?").replace("T", " "))
        self.restore_info.setText(txt)
        self.btn_restore.setEnabled(self.connected and not self._busy)

    def _do_restore(self) -> None:
        if not self._need_conn() or not self.restore_zip:
            return
        if QMessageBox.question(self, "Wiederherstellen?",
                                "Dateien aus dem Backup auf den Flipper schreiben?\n"
                                "Gleichnamige Dateien werden überschrieben.") != QMessageBox.StandardButton.Yes:
            return
        storage = self.storage
        path = self.restore_zip

        def fn(task: Task) -> object:
            with zipfile.ZipFile(path) as zf:
                entries = [i for i in zf.infolist() if i.filename.startswith("ext/") and not i.is_dir()]
                total = sum(i.file_size for i in entries) or 1
                done_b = 0
                for n, info in enumerate(entries, 1):
                    task.progress.emit(-2 - n, len(entries))
                    storage.send_bytes(zf.read(info), "/" + info.filename,  # type: ignore[union-attr]
                                       progress=lambda s, t, b=done_b: task.progress.emit(b + s, total))
                    done_b += info.file_size
            return len(entries)

        def prog(a: int, b: int) -> None:
            if a < -1:
                self.backup_label.setText("Stelle Datei %d von %d wieder her …" % (-a - 2, b))
            else:
                self.backup_progress.setValue(int(a * 1000 / max(b, 1)))

        def done(n: object) -> None:
            self.backup_progress.setValue(1000)
            self.backup_label.setText("Wiederherstellung fertig: %d Dateien" % n)
            self.notify("%d Dateien wiederhergestellt" % n, "ok")

        self.run_task(fn, done, "Stelle wieder her …", on_progress=prog)

    # ================================================================== #
    def closeEvent(self, event) -> None:  # noqa: N802
        self.settings.setValue("geometry", self.saveGeometry())
        self._stop_screen(wait=True)
        if self._task is not None and self._task.isRunning():
            self._task.wait(3000)
        if self.storage is not None:
            try:
                self.storage.close()
            except Exception:  # noqa: BLE001
                pass
        event.accept()


def main() -> int:
    import sys

    app = QApplication(sys.argv)
    app.setApplicationName("FlipKit")
    app.setStyle("Fusion")
    app.setStyleSheet(QSS)
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
