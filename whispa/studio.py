"""Artwork and controls for the dictation library."""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Slot
from PySide6.QtGui import (QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPixmap, QRadialGradient)
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from . import theme


def _spectrum(width: float) -> QLinearGradient:
    ink = QLinearGradient(0, 0, width, 0)
    for pos, color in ((0, "#16d9be"), (.31, "#71ffdf"), (.52, "#b6efff"),
                       (.75, "#8caaff"), (1, "#a482ff")):
        ink.setColorAt(pos, QColor(color))
    return ink


def brand_mark() -> QPixmap:
    pm = QPixmap(64, 64)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(_spectrum(32))
    p.setPen(Qt.PenStyle.NoPen)
    for i, height in enumerate((9, 21, 29, 16, 23, 11)):
        p.drawRoundedRect(QRectF(1 + i * 5.25, 16 - height / 2, 3.7, height), 1.85, 1.85)
    p.end()
    return pm


class HoldKeys(QWidget):
    """Show the configured shortcut as individual keycaps when they fit."""

    def __init__(self):
        super().__init__()
        self._keys = []
        row = QHBoxLayout(self)
        row.setContentsMargins(22, 0, 16, 18)
        row.setSpacing(5)
        self.hold = QLabel("Hold")
        self.hold.setObjectName("hold")
        row.addWidget(self.hold)
        row.addStretch()

    def set_keys(self, keys):
        if keys == self._keys:
            return
        self._keys = keys
        row = self.layout()
        while row.count() > 2:
            row.takeAt(1).widget().deleteLater()
        self.setToolTip("Hold " + " + ".join(keys) + " to dictate")
        for i, key in enumerate(keys):
            cap = QLabel(key)
            cap.setTextFormat(Qt.TextFormat.PlainText)
            cap.setObjectName("sideKey")
            cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
            cap.setMinimumWidth(0)
            row.insertWidget(i + 1, cap)


class VoiceMonitor(QWidget):
    """A section of the sidebar. No microphone access, animations or timers of its own."""

    def __init__(self):
        super().__init__()
        self._state = "idle"
        self._level = 0.
        self._status = ""
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setMinimumHeight(62)
        self.setMaximumHeight(212)
        self.caption = QLabel()
        self.caption.setObjectName("monitorCaption")
        self.caption.setWordWrap(True)
        self.detail = QLabel()
        self.detail.setObjectName("monitorDetail")
        box = QVBoxLayout(self)
        box.setContentsMargins(22, 0, 16, 13)
        box.setSpacing(3)
        box.addStretch()
        for label in (self.caption, self.detail):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            box.addWidget(label)

    def status(self, text: str):
        self._status = text
        self.setToolTip(text)
        self._update_text()

    def _update_text(self):
        title, _, detail = self._status.partition(" · ")
        if title == "Ready":
            title = "Ready to dictate"
        self.caption.setText({"listening": "Listening", "transcribing": "Transcribing",
                              "speaking": "Reading aloud"}.get(self._state, title))
        self.detail.setText(detail)
        self.detail.setVisible(bool(self.detail.text()))
        self.update()

    @Slot(str, float)
    def follow(self, state: str, level: float):
        self._level = level
        if state != self._state:
            self._state = state
            self._update_text()
        elif self.isVisible():
            self.update()

    def paintEvent(self, event):
        w, h = self.width(), self.caption.y() - 4
        if h < 44:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setClipRect(0, 0, w, h)
        p.translate(0, h * .5)
        # A fan of intersecting curves forms a folded ribbon. The crests move
        # with the dock's existing envelope, and come to rest between recordings.
        active = self._state != "idle"
        phase = time.monotonic() * 3 if active else 0
        level = min(1., self._level) if self._state in ("listening", "speaking") else 0.
        amp = .68 + .42 * level if active else .88
        shift = math.sin(phase) * .08
        for x, y, glow in ((.28, -.05, "#1daa9a"), (.77, .04, "#586bee")):
            halo = QRadialGradient(w * x, h * y, h * .45)
            color = QColor(glow)
            color.setAlpha(67 + int(48 * level))
            halo.setColorAt(0, color)
            color.setAlpha(0)
            halo.setColorAt(1, color)
            p.fillRect(QRectF(0, -h / 2, w, h), halo)
        pen = QPen(_spectrum(w), .9)
        for i in range(38):
            t = i / 37
            v = (t - .5) * 2
            a = h * amp
            # Mirror both control handles at the join to keep its tangent smooth.
            sway = math.sin(phase - 1.6 * t) if active else 0.
            center = QPointF((.49 + .16 * v + shift) * w, (.025 + .09 * v + .08 * sway) * a)
            handle = QPointF(.15 * w, (.46 - .64 * t + .12 * sway) * a)
            curve = QPainterPath(QPointF(-2, a * (.04 + .15 * v)))
            curve.cubicTo(QPointF(.17 * w, a * (.43 * v - .08)), center - handle, center)
            curve.cubicTo(center + handle, QPointF(.86 * w, a * (-.62 * v - .13)),
                          QPointF(w + 2, -a * .14 * v))
            # A travelling highlight follows the fold while speech is processed.
            glint = max(0., math.cos(phase - math.tau * t)) ** 9 if active else 0.
            p.setOpacity(min(1., .18 + .74 * abs(v) ** 4 + .51 * glint))
            pen.setWidthF(1.65 if i in (0, 37) else .9)
            p.setPen(pen)
            p.drawPath(curve)
            if i in (0, 37):
                p.setOpacity(.1 + .13 * level)
                pen.setWidthF(5.)
                p.setPen(pen)
                p.drawPath(curve)
        p.end()


def glyph(kind: str, color: str, size: int = 18) -> QIcon:
    """Small, baseline-aligned strokes drawn on a 20-unit grid."""
    pm = QPixmap(size * 2, size * 2)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 20, size / 20)
    p.setPen(QPen(QColor(color), 1.55, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                  Qt.PenJoinStyle.RoundJoin))

    def line(*points):
        path = QPainterPath(QPointF(*points[:2]))
        for i in range(2, len(points), 2):
            path.lineTo(*points[i:i+2])
        p.drawPath(path)

    if kind == "copy":
        p.drawRoundedRect(QRectF(7, 7, 10, 10), 2, 2)
        line(4, 13, 3, 13, 3, 4, 4, 3, 13, 3, 13, 4)
    elif kind == "done":
        line(3, 10, 8, 15, 17, 5)
    elif kind == "more":
        p.setBrush(QColor(color))
        for x in (4, 10, 16):
            p.drawEllipse(QPointF(x, 10), .6, .6)
    elif kind == "search":
        p.drawEllipse(QPointF(8.6, 8.6), 5.9, 5.9)
        line(13, 13, 17.5, 17.5)
    elif kind == "code":
        line(6, 6, 2, 10, 6, 14)
        line(14, 6, 18, 10, 14, 14)
        line(11.5, 4, 8.5, 16)
    elif kind == "mail":
        p.drawRoundedRect(QRectF(2, 4, 16, 12), 2, 2)
        line(3, 6, 10, 11, 17, 6)
    elif kind == "chat":
        p.drawRoundedRect(QRectF(2, 3, 16, 12), 4, 4)
        line(6, 15, 5, 18, 10, 15)
        line(6, 8, 14, 8)
        line(6, 11, 11, 11)
    elif kind == "web":
        p.drawEllipse(QPointF(10, 10), 7.5, 7.5)
        p.drawEllipse(QPointF(10, 10), 3.2, 7.5)
        line(3, 10, 17, 10)
    elif kind == "text":
        p.drawRoundedRect(QRectF(4, 2.5, 12, 15), 2, 2)
        for y in (7, 10, 13):
            line(7, y, 11 if y == 13 else 13, y)
    elif kind == "wave":
        for i, length in enumerate((4, 10, 16, 8, 4)):
            line(2 + 4 * i, 10 - length / 2, 2 + 4 * i, 10 + length / 2)
    p.end()
    return QIcon(pm)


class SourceMark(QLabel):
    """Show the kind of destination without looking up installed apps or their files."""

    _groups = (
        ("chat", "slack teams ms-teams discord signal whatsapp telegram messages chatgpt claude zoom",
         "#8151c2", "#c3a2fa"),
        ("code", "code cursor powershell cmd windowsterminal terminal iterm2 xcode", "#206cc0", "#85bcff"),
        ("mail", "outlook olk mail thunderbird gmail", "#a75925", "#ffb57f"),
        ("web", "chrome firefox msedge safari brave arc edge", "#007967", "#60d9bd"),
        ("text", "notepad notion obsidian winword word onenote notes", "#946912", "#e8c473"),
    )

    def __init__(self, app: str):
        super().__init__()
        self.setFixedSize(34, 34)
        key = app.lower().removesuffix(".exe").split(" ")[-1]
        for kind, names, light, dark in self._groups:
            if key in names.split():
                break
        else:
            kind, light, dark = "wave", "#556379", "#acb9cc"
        self._ink = kind, light, dark

    def recolor(self):
        kind, light, dark = self._ink
        color = dark if theme.current() == theme.DARK else light
        self.setPixmap(glyph(kind, color, 18).pixmap(QSize(18, 18), 2.0))
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tint = QColor(color)
        self.setStyleSheet(f"background: rgba({tint.red()}, {tint.green()}, {tint.blue()}, 26); "
                           "border-radius: 10px;")
