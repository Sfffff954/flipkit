"""
Wiederverwendbare Oberflächen-Bausteine für FlipKit:
Stil, Toast, Drag-&-Drop-Fläche, DuckyScript-Editor (Zeilennummern,
Highlighting, Autovervollständigung, Fehlermarkierungen) und die
Live-Bildschirm-Anzeige.
"""

from __future__ import annotations

import os
import re
from typing import Dict, List, Optional

from PyQt6.QtCore import QRect, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFont,
    QImage,
    QPainter,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextCursor,
    QTextFormat,
    QTransform,
)
from PyQt6.QtWidgets import (
    QCompleter,
    QFileDialog,
    QFrame,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from . import ducky
from .flipper import (
    KEY_BACK,
    KEY_DOWN,
    KEY_LEFT,
    KEY_OK,
    KEY_RIGHT,
    KEY_UP,
    SCREEN_H,
    SCREEN_W,
)

ACCENT = "#ff8200"
LCD_ON = QColor("#1b1408")
LCD_OFF = QColor("#ff8a14")

QSS = """
* { font-family: "Inter", "Noto Sans", "DejaVu Sans", sans-serif; font-size: 10.5pt; color: #e6e6e6; }
QMainWindow, QWidget#root, QDialog { background: #16171b; }
QWidget#sidebar { background: #101114; border-right: 1px solid #24262c; }
QLabel#brand { font-size: 15pt; font-weight: 800; color: #ffffff; padding: 18px 18px 6px 18px; }
QLabel#brandSub { color: #6c7079; padding: 0 18px 14px 18px; font-size: 9pt; }
QListWidget#nav { background: transparent; border: none; outline: 0; }
QListWidget#nav::item { padding: 11px 14px; margin: 2px 10px; border-radius: 9px; color: #a8abb3; }
QListWidget#nav::item:hover { background: #1d1f24; color: #ffffff; }
QListWidget#nav::item:selected { background: rgba(255,130,0,0.14); color: ACCENT; font-weight: 700; }
QLabel#h1 { font-size: 21pt; font-weight: 800; color: #ffffff; }
QLabel#h2 { font-size: 12.5pt; font-weight: 700; color: #ffffff; }
QLabel#sub, QLabel#muted { color: #8b8f98; }
QLabel#big { font-size: 16pt; font-weight: 800; color: #ffffff; }
QLabel#key { color: #8b8f98; }
QLabel#val { color: #ffffff; font-weight: 600; }
QFrame#card { background: #1d1f24; border: 1px solid #2a2d34; border-radius: 14px; }
QFrame#drop { background: #18191d; border: 2px dashed #3a3d45; border-radius: 14px; }
QFrame#drop[hl="true"] { border-color: ACCENT; background: rgba(255,130,0,0.07); }
QPushButton { background: #2a2d34; border: 1px solid #34373f; border-radius: 9px; padding: 8px 14px; }
QPushButton:hover { background: #33363e; border-color: #40444d; }
QPushButton:pressed { background: #25272d; }
QPushButton:disabled { color: #5c5f66; background: #202227; border-color: #26282e; }
QPushButton#primary { background: ACCENT; color: #141414; border: none; font-weight: 800; padding: 10px 20px; }
QPushButton#primary:hover { background: #ff9a33; }
QPushButton#primary:disabled { background: #5a3f22; color: #2a2a2a; }
QPushButton#danger { background: #3a2226; border-color: #5a2e34; color: #ff8a8a; }
QPushButton#danger:hover { background: #4a282d; }
QPushButton#chip { border-radius: 14px; padding: 5px 12px; font-size: 9.5pt; background: #22242a; }
QPushButton#chip:hover { border-color: ACCENT; color: ACCENT; }
QPushButton#pad { background: #2a2d34; border-radius: 29px; font-size: 14pt; font-weight: 800; padding: 0; }
QPushButton#pad:pressed { background: ACCENT; color: #141414; }
QPushButton#padOk { background: ACCENT; color: #141414; border: none; border-radius: 29px; font-weight: 800; padding: 0; }
QPushButton#padOk:pressed { background: #ffb366; }
QPushButton#tile { background: #1d1f24; border: 1px solid #2a2d34; border-radius: 14px;
                   padding: 16px; text-align: left; font-size: 11pt; font-weight: 700; }
QPushButton#tile:hover { border-color: ACCENT; background: #22242a; }
QLineEdit, QPlainTextEdit, QListWidget, QComboBox {
    background: #121317; border: 1px solid #2a2d34; border-radius: 9px; padding: 6px;
    selection-background-color: ACCENT; selection-color: #141414; }
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus { border-color: ACCENT; }
QListWidget::item { padding: 6px 6px; border-radius: 6px; }
QListWidget::item:selected { background: rgba(255,130,0,0.18); color: #ffffff; }
QListWidget::item:hover { background: #1d1f24; }
QListView { background: #1d1f24; border: 1px solid #34373f; border-radius: 8px; padding: 4px;
            selection-background-color: ACCENT; selection-color: #141414; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView { background: #1d1f24; border: 1px solid #2a2d34; selection-background-color: ACCENT; }
QTabWidget::pane { border: none; }
QTabBar::tab { background: transparent; color: #8b8f98; padding: 8px 6px; border: none;
               border-bottom: 2px solid transparent; font-weight: 600; }
QTabBar::tab:selected { color: ACCENT; border-bottom: 2px solid ACCENT; }
QTabBar::tab:hover { color: #ffffff; }
QMenu { background: #1d1f24; border: 1px solid #34373f; padding: 4px; }
QMenu::item { padding: 7px 18px; border-radius: 6px; }
QMenu::item:selected { background: ACCENT; color: #141414; }
QProgressBar { background: #121317; border: none; border-radius: 5px; max-height: 10px; text-align: center; color: transparent; }
QProgressBar::chunk { background: ACCENT; border-radius: 5px; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #34373f; border-radius: 4px; min-height: 30px; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: #34373f; border-radius: 4px; min-width: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }
QCheckBox { spacing: 8px; }
QCheckBox::indicator { width: 18px; height: 18px; border-radius: 5px; border: 1px solid #3a3d45; background: #121317; }
QCheckBox::indicator:checked { background: ACCENT; border-color: ACCENT; }
QListWidget::indicator { width: 16px; height: 16px; border-radius: 4px; border: 1px solid #3a3d45; background: #121317; }
QListWidget::indicator:checked { background: ACCENT; border-color: ACCENT; }
QStatusBar { background: #101114; color: #8b8f98; border-top: 1px solid #24262c; }
QSplitter::handle { background: #16171b; }
QToolTip { background: #2a2d34; color: #ffffff; border: 1px solid #3a3d45; padding: 4px; }
""".replace("ACCENT", ACCENT)


# ---------------------------------------------------------------------- #
# Kleine Helfer
# ---------------------------------------------------------------------- #
def card() -> QFrame:
    f = QFrame()
    f.setObjectName("card")
    return f


def label(text: str, name: str = "", wrap: bool = False) -> QLabel:
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    return lb


def button(text: str, name: str = "", tip: str = "") -> QPushButton:
    b = QPushButton(text)
    if name:
        b.setObjectName(name)
    if tip:
        b.setToolTip(tip)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def repolish(w: QWidget) -> None:
    w.style().unpolish(w)
    w.style().polish(w)


def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d %s" if unit == "B" else "%.1f %s") % (n, unit)
        n /= 1024
    return "%.1f GB" % n


def mono_font(size: int = 11) -> QFont:
    f = QFont("JetBrains Mono")
    f.setStyleHint(QFont.StyleHint.Monospace)
    f.setFamilies(["JetBrains Mono", "Fira Code", "DejaVu Sans Mono", "monospace"])
    f.setPointSize(size)
    return f


# ---------------------------------------------------------------------- #
class Toast(QLabel):
    """Kurze Einblendung oben rechts."""

    COLORS = {"info": "#2a2d34", "ok": "#1d6b42", "err": "#8e2b2b", "warn": "#7a5414"}

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.hide()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def show_msg(self, text: str, kind: str = "info") -> None:
        self.setStyleSheet(
            "background:%s; color:#fff; padding:11px 18px; border-radius:11px;"
            "font-weight:600; border:1px solid rgba(255,255,255,0.08);" % self.COLORS[kind]
        )
        self.setText(text)
        self.adjustSize()
        self.reposition()
        self.raise_()
        self.show()
        self._timer.start(4000)

    def reposition(self) -> None:
        p = self.parentWidget()
        self.move(p.width() - self.width() - 24, 20)


class DropZone(QFrame):
    """Fläche für Drag & Drop von Dateien; Klick öffnet einen Dateidialog."""

    files_dropped = pyqtSignal(list)

    def __init__(self, title: str, hint: str) -> None:
        super().__init__()
        self.setObjectName("drop")
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(120)
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon = label("⇪")
        icon.setStyleSheet("font-size: 28pt; color: %s;" % ACCENT)
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        t = label(title, "h2")
        t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h = label(hint, "muted")
        h.setAlignment(Qt.AlignmentFlag.AlignCenter)
        for w in (icon, t, h):
            lay.addWidget(w)

    def _hl(self, on: bool) -> None:
        self.setProperty("hl", "true" if on else "false")
        repolish(self)

    def mousePressEvent(self, e) -> None:  # noqa: N802
        files, _ = QFileDialog.getOpenFileNames(self, "Dateien auswählen")
        if files:
            self.files_dropped.emit(files)

    def dragEnterEvent(self, e) -> None:  # noqa: N802
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self._hl(True)

    def dragLeaveEvent(self, e) -> None:  # noqa: N802
        self._hl(False)

    def dropEvent(self, e) -> None:  # noqa: N802
        self._hl(False)
        paths: List[str] = []
        for u in e.mimeData().urls():
            p = u.toLocalFile()
            if os.path.isfile(p):
                paths.append(p)
            elif os.path.isdir(p):
                for root, _d, files in os.walk(p):
                    paths += [os.path.join(root, f) for f in files]
        if paths:
            self.files_dropped.emit(paths)


# ---------------------------------------------------------------------- #
# DuckyScript-Editor
# ---------------------------------------------------------------------- #
class DuckyHighlighter(QSyntaxHighlighter):
    def __init__(self, doc) -> None:
        super().__init__(doc)

        def fmt(color: str, bold: bool = False, italic: bool = False) -> QTextCharFormat:
            f = QTextCharFormat()
            f.setForeground(QColor(color))
            if bold:
                f.setFontWeight(QFont.Weight.Bold)
            f.setFontItalic(italic)
            return f

        self.f_comment = fmt("#6c7079", italic=True)
        self.f_cmd = fmt(ACCENT, bold=True)
        self.f_mod = fmt("#6cb6ff", bold=True)
        self.f_key = fmt("#c792ea", bold=True)
        self.f_string = fmt("#b5e48c")
        self.f_num = fmt("#f0c674")
        self.f_bad = fmt("#ff6b6b")
        self.f_bad.setUnderlineStyle(QTextCharFormat.UnderlineStyle.WaveUnderline)
        self.f_bad.setUnderlineColor(QColor("#ff6b6b"))
        self.known = set(ducky.ALL_COMMANDS)

    def highlightBlock(self, text: str) -> None:  # noqa: N802
        s = text.lstrip()
        if not s:
            return
        off = len(text) - len(s)
        first = s.split(" ", 1)[0]
        up = first.upper()
        end = off + len(first)
        if up == "REM":
            self.setFormat(0, len(text), self.f_comment)
            return
        if up in ducky.TEXT_CMDS:
            self.setFormat(off, len(first), self.f_cmd)
            self.setFormat(end, len(text) - end, self.f_string)
            return
        parts = [p for p in re.split(r"-", up) if p]
        if parts and all(p in ducky.MODIFIERS for p in parts):
            self.setFormat(off, len(first), self.f_mod)
            # Modifier/Taste dahinter
            for m in re.finditer(r"\S+", text[end:]):
                tok = m.group().upper()
                f = self.f_mod if tok in ducky.MODIFIERS else self.f_key
                self.setFormat(end + m.start(), m.end() - m.start(), f)
            return
        if up in ducky.SPECIAL_KEYS:
            self.setFormat(off, len(first), self.f_key)
        elif up in self.known:
            self.setFormat(off, len(first), self.f_cmd)
        else:
            self.setFormat(off, len(first), self.f_bad)
        for m in re.finditer(r"(?<![\w.])-?\d+\b", text[end:]):
            self.setFormat(end + m.start(), m.end() - m.start(), self.f_num)
        if up in ("HOLD", "RELEASE", "MEDIA", "SYSRQ", "GLOBE"):
            for m in re.finditer(r"\S+", text[end:]):
                self.setFormat(end + m.start(), m.end() - m.start(), self.f_key)


class _LineArea(QWidget):
    def __init__(self, editor: "CodeEditor") -> None:
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.editor.line_area_width(), 0)

    def paintEvent(self, e) -> None:  # noqa: N802
        self.editor.paint_line_area(e)

    def mousePressEvent(self, e) -> None:  # noqa: N802
        self.editor.setFocus()


class CodeEditor(QPlainTextEdit):
    """Editor mit Zeilennummern, Fehlerpunkten, aktueller Zeile und
    Autovervollständigung der DuckyScript-Befehle (ab 2 Buchstaben oder Strg+Leertaste)."""

    def __init__(self) -> None:
        super().__init__()
        self.issues: Dict[int, str] = {}
        self.play_line: Optional[int] = None
        self.setFont(mono_font(11))
        self.setTabStopDistance(28)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setStyleSheet("QPlainTextEdit { border: none; background: #121317; padding: 6px; }")
        self.area = _LineArea(self)
        self.blockCountChanged.connect(self._update_width)
        self.updateRequest.connect(self._update_area)
        self.cursorPositionChanged.connect(self._refresh_selections)
        self._update_width()
        self._refresh_selections()
        self.highlighter = DuckyHighlighter(self.document())

        self.completer = QCompleter(ducky.completion_words(), self)
        self.completer.setWidget(self)
        self.completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.completer.setMaxVisibleItems(8)
        self.completer.activated.connect(self._insert_completion)
        self.completer.popup().setFont(mono_font(10))

    # ---- Zeilennummern ------------------------------------------------ #
    def line_area_width(self) -> int:
        digits = max(2, len(str(max(1, self.blockCount()))))
        return 24 + self.fontMetrics().horizontalAdvance("9") * digits

    def _update_width(self, *_a) -> None:
        self.setViewportMargins(self.line_area_width(), 0, 0, 0)

    def _update_area(self, rect, dy) -> None:
        if dy:
            self.area.scroll(0, dy)
        else:
            self.area.update(0, rect.y(), self.area.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self._update_width()

    def resizeEvent(self, e) -> None:  # noqa: N802
        super().resizeEvent(e)
        cr = self.contentsRect()
        self.area.setGeometry(QRect(cr.left(), cr.top(), self.line_area_width(), cr.height()))

    def paint_line_area(self, e) -> None:
        p = QPainter(self.area)
        p.fillRect(e.rect(), QColor("#0f1013"))
        block = self.firstVisibleBlock()
        no = block.blockNumber()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + round(self.blockBoundingRect(block).height())
        cur = self.textCursor().blockNumber()
        fh = self.fontMetrics().height()
        while block.isValid() and top <= e.rect().bottom():
            if block.isVisible() and bottom >= e.rect().top():
                lvl = self.issues.get(no + 1)
                if lvl:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor("#ff6b6b" if lvl == "error" else "#f0c674"))
                    p.drawEllipse(6, top + (fh - 7) // 2, 7, 7)
                if self.play_line == no + 1:
                    p.setPen(QColor("#2ecc71"))
                    p.drawText(2, top, 14, fh, Qt.AlignmentFlag.AlignLeft, "▶")
                p.setPen(QColor(ACCENT if no == cur else "#565a63"))
                p.drawText(0, top, self.area.width() - 8, fh, Qt.AlignmentFlag.AlignRight, str(no + 1))
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            no += 1

    # ---- Markierungen ------------------------------------------------- #
    def _refresh_selections(self) -> None:
        sels = []
        doc = self.document()
        for line, lvl in self.issues.items():
            blk = doc.findBlockByNumber(line - 1)
            if not blk.isValid():
                continue
            s = QTextEdit.ExtraSelection()
            s.format.setBackground(QColor(255, 107, 107, 26) if lvl == "error" else QColor(240, 198, 116, 20))
            s.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
            s.cursor = QTextCursor(blk)
            sels.append(s)
        if self.play_line:
            blk = doc.findBlockByNumber(self.play_line - 1)
            if blk.isValid():
                s = QTextEdit.ExtraSelection()
                s.format.setBackground(QColor(46, 204, 113, 40))
                s.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
                s.cursor = QTextCursor(blk)
                sels.append(s)
        cur = QTextEdit.ExtraSelection()
        cur.format.setBackground(QColor("#1a1c21"))
        cur.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
        cur.cursor = self.textCursor()
        cur.cursor.clearSelection()
        sels.insert(0, cur)
        self.setExtraSelections(sels)

    def set_issues(self, issues: List["ducky.Issue"]) -> None:
        self.issues = {}
        for i in issues:
            if self.issues.get(i.line) != "error":
                self.issues[i.line] = i.level
        self._refresh_selections()
        self.area.update()

    def set_play_line(self, line: Optional[int]) -> None:
        self.play_line = line
        if line:
            blk = self.document().findBlockByNumber(line - 1)
            if blk.isValid():
                c = QTextCursor(blk)
                self.setTextCursor(c)
                self.ensureCursorVisible()
        self._refresh_selections()
        self.area.update()

    def goto_line(self, line: int) -> None:
        blk = self.document().findBlockByNumber(max(0, line - 1))
        if blk.isValid():
            c = QTextCursor(blk)
            c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
            self.setTextCursor(c)
            self.centerCursor()
            self.setFocus()

    def insert_line(self, text: str) -> None:
        """Fügt Text als eigene Zeile(n) an der Cursorposition ein."""
        cur = self.textCursor()
        if cur.block().text().strip():
            cur.movePosition(QTextCursor.MoveOperation.EndOfBlock)
            cur.insertText("\n")
        cur.insertText(text if (text.endswith(" ") or text.endswith("\n")) else text + "\n")
        self.setTextCursor(cur)
        self.setFocus()

    # ---- Autovervollständigung ---------------------------------------- #
    def _prefix(self) -> Optional[str]:
        c = self.textCursor()
        before = c.block().text()[:c.positionInBlock()]
        m = re.fullmatch(r"\s*([A-Za-z_\-]*)", before)
        return m.group(1) if m else None

    def _insert_completion(self, word: str) -> None:
        c = self.textCursor()
        prefix = self._prefix() or ""
        for _ in range(len(prefix)):
            c.deletePreviousChar()
        c.insertText(word + (" " if word in ducky.NEEDS_ARG else ""))
        self.setTextCursor(c)

    def keyPressEvent(self, e) -> None:  # noqa: N802
        popup = self.completer.popup()
        if popup.isVisible() and e.key() in (Qt.Key.Key_Enter, Qt.Key.Key_Return, Qt.Key.Key_Escape,
                                             Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            if e.key() == Qt.Key.Key_Tab:
                idx = popup.currentIndex()
                if idx.isValid():
                    self.completer.activated.emit(idx.data())
                    popup.hide()
                    return
            e.ignore()
            return
        ctrl_space = (e.key() == Qt.Key.Key_Space and e.modifiers() & Qt.KeyboardModifier.ControlModifier)
        if not ctrl_space:
            super().keyPressEvent(e)
        prefix = self._prefix()
        typed = bool(e.text()) and (e.text().isalnum() or e.text() in "_-")
        if prefix is None or (not ctrl_space and (len(prefix) < 2 or not typed)):
            popup.hide()
            return
        if prefix != self.completer.completionPrefix():
            self.completer.setCompletionPrefix(prefix)
            popup.setCurrentIndex(self.completer.completionModel().index(0, 0))
        count = self.completer.completionCount()
        if count == 0 or (count == 1 and self.completer.currentCompletion().upper() == prefix.upper()):
            popup.hide()
            return
        r = self.cursorRect()
        r.translate(self.line_area_width(), 4)
        r.setWidth(popup.sizeHintForColumn(0) + popup.verticalScrollBar().sizeHint().width() + 30)
        self.completer.complete(r)


# ---------------------------------------------------------------------- #
# Live-Bildschirm
# ---------------------------------------------------------------------- #
KEYMAP = {
    Qt.Key.Key_Up: KEY_UP, Qt.Key.Key_W: KEY_UP,
    Qt.Key.Key_Down: KEY_DOWN, Qt.Key.Key_S: KEY_DOWN,
    Qt.Key.Key_Left: KEY_LEFT, Qt.Key.Key_A: KEY_LEFT,
    Qt.Key.Key_Right: KEY_RIGHT, Qt.Key.Key_D: KEY_RIGHT,
    Qt.Key.Key_Return: KEY_OK, Qt.Key.Key_Enter: KEY_OK, Qt.Key.Key_Space: KEY_OK,
    Qt.Key.Key_Backspace: KEY_BACK, Qt.Key.Key_Escape: KEY_BACK,
}


def frame_to_image(data: bytes, orientation: int = 0) -> QImage:
    """128x64-Flipper-Frame -> QImage (orange LCD-Optik)."""
    px = bytearray(SCREEN_W * SCREEN_H)
    for page in range(SCREEN_H // 8):
        base = page * SCREEN_W
        row_block = data[base:base + SCREEN_W]
        for bit in range(8):
            row = (page * 8 + bit) * SCREEN_W
            mask = 1 << bit
            px[row:row + SCREEN_W] = bytes(1 if b & mask else 0 for b in row_block)
    img = QImage(bytes(px), SCREEN_W, SCREEN_H, SCREEN_W, QImage.Format.Format_Indexed8)
    img.setColorTable([LCD_OFF.rgb(), LCD_ON.rgb()])
    img = img.convertToFormat(QImage.Format.Format_RGB32)  # eigene Kopie der Daten
    if orientation == 1:
        img = img.transformed(QTransform().rotate(180))
    return img


class ScreenView(QWidget):
    """Zeigt den Flipper-Bildschirm groß an und nimmt Tastatureingaben an."""

    key_event = pyqtSignal(int, bool)  # taste, gedrückt?

    def __init__(self) -> None:
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(SCREEN_W * 3 + 48, SCREEN_H * 3 + 48)
        self.image: Optional[QImage] = None
        self.placeholder = "Live-Bildschirm startet, sobald der Flipper verbunden ist."

    def set_frame(self, data: bytes, orientation: int) -> None:
        self.image = frame_to_image(data, orientation)
        self.update()

    def clear(self, text: str = "") -> None:
        self.image = None
        if text:
            self.placeholder = text
        self.update()

    def scaled_image(self, scale: int = 4) -> Optional[QImage]:
        if self.image is None:
            return None
        return self.image.scaled(SCREEN_W * scale, SCREEN_H * scale,
                                 Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.FastTransformation)

    def paintEvent(self, e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        scale = max(1, int(min((w - 48) / SCREEN_W, (h - 48) / SCREEN_H)))
        iw, ih = SCREEN_W * scale, SCREEN_H * scale
        x, y = (w - iw) // 2, (h - ih) // 2
        # Gehäuse
        p.setPen(QColor("#2a2d34") if not self.hasFocus() else QColor(ACCENT))
        p.setBrush(QColor("#0e0f12"))
        p.drawRoundedRect(x - 18, y - 18, iw + 36, ih + 36, 18, 18)
        if self.image is not None:
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
            p.drawImage(QRect(x, y, iw, ih), self.image)
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#2a1a08"))
            p.drawRect(x, y, iw, ih)
            p.setPen(QColor("#8b8f98"))
            p.drawText(QRect(x + 20, y, iw - 40, ih), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                       self.placeholder)

    def mousePressEvent(self, e) -> None:  # noqa: N802
        self.setFocus()

    def keyPressEvent(self, e) -> None:  # noqa: N802
        k = KEYMAP.get(e.key())
        if k is None:
            return super().keyPressEvent(e)
        if not e.isAutoRepeat():
            self.key_event.emit(k, True)

    def keyReleaseEvent(self, e) -> None:  # noqa: N802
        k = KEYMAP.get(e.key())
        if k is None:
            return super().keyReleaseEvent(e)
        if not e.isAutoRepeat():
            self.key_event.emit(k, False)
