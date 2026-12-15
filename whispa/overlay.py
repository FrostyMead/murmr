"""The floating "pill" at the bottom of the screen.

idle         a slim bar (hover: hint text, click: hands-free dictation, drag: move + snap)
listening    expands into a stereo trace of recent microphone levels
locked       hands-free: adds cancel (x) and stop buttons
transcribing a shimmer wave while Parakeet runs
speaking     read aloud: blue bars follow the voice; pause/play, skip sentence, stop

On the left/right screen edge the pill stands upright; text (hints, messages)
still reads horizontally and opens inward from the edge.
message      short status text (errors, "Didn't catch that")
"""

from __future__ import annotations

import logging
import math
import sys
import time
from collections import deque
from typing import Callable

from PySide6.QtCore import (QEasingCurve, QPoint, QPointF, QPropertyAnimation, QRect, QRectF, Qt,
                            QTimer, Signal)
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetricsF, QGuiApplication, QLinearGradient, QPainter, QPainterPath, QPen, QRegion
from PySide6.QtWidgets import QWidget

log = logging.getLogger(__name__)

N_BARS = 21
DRAG_TEXT = "Release to snap"
ANCHORS = ("bottom-center", "bottom-left", "bottom-right", "top-center", "top-left", "top-right",
           "middle-left", "middle-right")
ANCHOR_LABELS = {
    "bottom-center": "Bottom centre", "bottom-left": "Bottom left", "bottom-right": "Bottom right",
    "top-center": "Top centre", "top-left": "Top left", "top-right": "Top right",
    "middle-left": "Left edge", "middle-right": "Right edge",
}
FG = QColor(255, 255, 255)
STOP_RED = QColor(255, 80, 80)
ERROR_TEXT = QColor(255, 150, 150)


def _left_button_down() -> bool:
    # Qt's last event can still say "pressed" after another window took capture.
    if QGuiApplication.platformName() == "windows":
        import ctypes

        user32 = ctypes.windll.user32
        button = 2 if user32.GetSystemMetrics(23) else 1  # SM_SWAPBUTTON
        return bool(user32.GetAsyncKeyState(button) & 0x8000)
    return bool(QGuiApplication.mouseButtons() & Qt.MouseButton.LeftButton)


def _level_to_unit(rms: float) -> float:
    db = 20 * math.log10(max(rms, 1e-7))
    return min(1.0, max(0.0, (db + 52) / 38))


class Overlay(QWidget):
    monitor_changed = Signal(str, float)  # the main window can mirror the dock without polling
    idle_clicked = Signal()
    stop_clicked = Signal()
    cancel_clicked = Signal()
    transcribing_clicked = Signal()  # a click on the pill while it transcribes: cancel it
    anchor_changed = Signal(str)
    speak_pause_clicked = Signal()
    speak_skip_clicked = Signal()
    speak_stop_clicked = Signal()

    WIN_W, WIN_H = 360, 200
    MARGIN = 16  # gap between the pill and the screen edge
    PAD = 6  # pill inset inside this (transparent) window
    DRAG_THRESHOLD = 5

    def __init__(self, level_fn: Callable[[], float], hint: str, show_idle: bool = True,
                 anchor: str = "bottom-center"):
        super().__init__(None)
        flags = (Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                 | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus
                 | Qt.WindowType.NoDropShadowWindowHint)
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.setWindowTitle("Murmr")
        self.resize(self.WIN_W, self.WIN_H)

        self.level_fn = level_fn
        self.hint = hint
        self.show_idle = show_idle
        self.state = "idle"
        self.locked = False
        self._message: str | None = None
        self._message_error = False
        self._message_until = 0.0
        self._hover = False
        self._w, self._h = 0.0, 0.0
        self._alpha = 0.0
        self._level = 0.0
        self._bars = [0.0] * N_BARS
        self._history = deque([0.] * N_BARS, maxlen=N_BARS)
        self._t0 = self._last_tick = self._sample_at = time.monotonic()
        self._monitor_at = 0.
        self._hover_until = 0.
        self._drag_check = 0.
        self._mac_tweaked = False
        self.anchor = anchor if anchor in ANCHORS else "bottom-center"
        self.mode = "dictate"
        self.speak_level_fn: Callable[[], float] = lambda: 0.0
        self.speak_paused = False
        self.speak_loading = False
        self.speak_can_skip = True
        self._press_global: QPoint | None = None
        self._press_win = QPoint()
        self._press_local = QPointF()
        self._dragging = False
        self._snap_anim = QPropertyAnimation(self, b"pos", self)
        self._snap_anim.setDuration(240)
        self._snap_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._font = QFont(self.font())
        self._font.setPixelSize(12)
        self._font.setWeight(QFont.Weight.Medium)

        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self._place()
        self._update_mask()
        self._ensure_running()

    # -- public API ------------------------------------------------------
    def set_state(self, state: str) -> None:
        if state in ("idle", "transcribing"):
            self.locked = False
        if state == self.state:
            return
        self._hover = False
        if state in ("listening", "speaking"):
            self._level = 0.
            self._history = deque([0.] * N_BARS, maxlen=N_BARS)
            self._bars = [0.] * N_BARS
            self._sample_at = time.monotonic()
        if state != "idle" and self.state == "idle":
            self._place()  # follow the screen the cursor is on
        self.state = state
        self.monitor_changed.emit(state, 0.)
        self._ensure_running()

    def set_mode(self, mode: str) -> None:
        """'command' tints the pill violet so you can tell you're editing, not dictating."""
        self.mode = mode
        self.update()

    def set_speaking(self, active: bool, *, paused: bool = False, loading: bool = False,
                     can_skip: bool = True) -> None:
        """Show (or hide) the read-aloud controls. Dictation takes priority over them."""
        self.speak_paused, self.speak_loading, self.speak_can_skip = paused, loading, can_skip
        if active and self.state == "idle":
            self.set_state("speaking")
        elif not active and self.state == "speaking":
            self.set_state("idle")
        self._ensure_running()

    def set_locked(self, locked: bool) -> None:
        self.locked = locked
        self._ensure_running()

    def dismiss_message(self) -> None:
        self._message = None
        self._ensure_running()

    def flash(self, text: str, error: bool = False, seconds: float = 1.8) -> None:
        self._hover = False
        self._message, self._message_error = text, error
        self._message_until = time.monotonic() + seconds
        self._place()
        self._ensure_running()

    def set_anchor(self, anchor: str) -> None:
        """Move the pill to one of the snap positions (from Settings)."""
        if anchor not in ANCHORS:
            return
        self.anchor = anchor
        self._place()
        self._ensure_running()

    # -- geometry --------------------------------------------------------
    @staticmethod
    def _screen_at(point: QPoint):
        return QGuiApplication.screenAt(point) or QGuiApplication.primaryScreen()

    def _window_pos(self, anchor: str, area: QRect) -> QPoint:
        """Where this window goes so the pill sits MARGIN from the screen edges."""
        v, h = anchor.split("-")
        m, p = self.MARGIN, self.PAD
        if h == "left":
            x = area.left() + m - p
        elif h == "right":
            x = area.left() + area.width() - m - self.WIN_W + p
        else:
            x = area.left() + (area.width() - self.WIN_W) // 2
        if v == "top":
            y = area.top() + m - p
        elif v == "bottom":
            y = area.top() + area.height() - m - self.WIN_H + p
        else:
            y = area.top() + (area.height() - self.WIN_H) // 2
        return QPoint(x, y)

    def _place(self) -> None:
        screen = self._screen_at(QCursor.pos())  # follow the screen you're working on
        if screen is None or self._dragging or self._snap_anim.state() == QPropertyAnimation.State.Running:
            return
        self.move(self._window_pos(self.anchor, screen.availableGeometry()))

    def _anchor_points(self, area: QRect) -> dict[str, QPointF]:
        """Screen point where the pill's centre sits for each snap position."""
        m = self.MARGIN
        points = {}
        for a in ANCHORS:
            v, h = a.split("-")
            half_w = 17 if v == "middle" else 58  # side spots hold a narrow vertical pill
            if h == "left":
                x = area.left() + m + half_w
            elif h == "right":
                x = area.left() + area.width() - m - half_w
            else:
                x = area.center().x()
            if v == "top":
                y = area.top() + m + 17
            elif v == "bottom":
                y = area.top() + area.height() - m - 17
            else:
                y = area.center().y()
            points[a] = QPointF(x, y)
        return points

    @property
    def vertical(self) -> bool:
        """On the left/right edge the pill stands upright (text still reads horizontally)."""
        return self.anchor in ("middle-left", "middle-right")

    def _shape(self, length: float, thickness: float) -> tuple[float, float]:
        return (thickness, length) if self.vertical else (length, thickness)

    def _target(self) -> tuple[float, float, float]:
        """(width, height, opacity) the pill is animating towards."""
        if self._dragging:
            fm = QFontMetricsF(self._font)
            return fm.horizontalAdvance(DRAG_TEXT) + 32, 28, 1.0
        if self._message:
            fm = QFontMetricsF(self._font)
            return min(self.WIN_W - 8, fm.horizontalAdvance(self._message) + 36), 32, 1.0
        if self.state == "listening":
            return (*self._shape(164 if self.locked else 112, 34), 1.0)
        if self.state == "transcribing":
            return (*self._shape(86, 26), 1.0)
        if self.state == "speaking":
            return (*self._shape(196 if self.speak_can_skip else 172, 34), 1.0)
        if self._hover:
            fm = QFontMetricsF(self._font)
            return min(self.WIN_W - 8, fm.horizontalAdvance(self.hint) + 32), 28, 1.0
        return (*self._shape(40, 8), 0.78 if self.show_idle else 0.0)

    def _pill_rect(self, anchor: str | None = None) -> QRectF:
        """The pill inside this window. It grows away from the screen edge it's snapped to."""
        v, h = (anchor or self.anchor).split("-")
        p = self.PAD
        if h == "left":
            x = p
        elif h == "right":
            x = self.WIN_W - p - self._w
        else:
            x = (self.WIN_W - self._w) / 2
        if v == "top":
            y = p
        elif v == "bottom":
            y = self.WIN_H - p - self._h
        else:
            y = (self.WIN_H - self._h) / 2
        return QRectF(x, y, self._w, self._h)

    # -- animation -------------------------------------------------------
    def _ensure_running(self) -> None:
        if not self._timer.isActive():
            self._last_tick = time.monotonic()
            self._timer.start(16)
        if not self.isVisible():
            self.show()
            self._apply_platform_tweaks()

    def _tick(self) -> None:
        now = time.monotonic()
        dt = min(0.08, max(0.004, now - self._last_tick))
        self._last_tick = now
        if self._message and now > self._message_until:
            self._message = None
        if self._hover and (now >= self._hover_until or
                            not self._pill_rect().adjusted(-3, -3, 3, 3).contains(
                                QPointF(self.mapFromGlobal(QCursor.pos())))):
            self._hover = False
        if self._dragging and now >= self._drag_check and not _left_button_down():
            self._end_drag()
        tw, th, ta = self._target()
        # Frame-time driven easing keeps the motion consistent on busy PCs.
        self._w += (tw - self._w) * (1 - math.exp(-dt * 22))
        self._h += (th - self._h) * (1 - math.exp(-dt * 29))
        self._alpha += (ta - self._alpha) * (1 - math.exp(-dt * 19))
        if self.state == "listening" or self.state == "speaking":
            level = self.level_fn() if self.state == "listening" else (
                0. if self.speak_paused else self.speak_level_fn())
            raw = _level_to_unit(level)
            self._level += (raw - self._level) * (1 - math.exp(-dt * (55 if raw > self._level else 10)))
            if now - self._sample_at >= .027:
                self._history.appendleft(self._level)
                self._sample_at = now
            # A syllable blooms in the middle and travels out toward each end.
            for i in range(N_BARS):
                x = i - N_BARS // 2
                envelope = math.cos(x * 1.45 / (N_BARS // 2)) ** .65
                sample = self._history[abs(x)]
                ripple = .72 + .28 * math.cos(x * 1.38 - (now - self._t0) * 11)
                value = sample * envelope * ripple
                self._bars[i] += (value - self._bars[i]) * (1 - math.exp(-dt * 32))

        if self.state != "idle" and now - self._monitor_at >= .032:
            self._monitor_at = now
            self.monitor_changed.emit(self.state, self._level)

        settled = (abs(tw - self._w) < 0.3 and abs(th - self._h) < 0.3
                   and abs(ta - self._alpha) < 0.01)
        idle_now = self.state == "idle" and not (self._message or self._hover or self._dragging)
        if settled and idle_now:
            self._w, self._h, self._alpha = tw, th, ta
            self._timer.stop()
            if ta == 0.0:
                self.hide()
        self._update_mask()
        # Keep active motion smooth. Static hints only need a check for expiry.
        want = 100 if settled and (self._hover or self._message or self._dragging) else 16
        if self._timer.interval() != want:
            self._timer.setInterval(want)
        self.update()

    def _update_mask(self) -> None:
        r = self._pill_rect().adjusted(-2, -2, 2, 2).toAlignedRect()
        if r != getattr(self, "_mask_rect", None):
            self._mask_rect = r
            self.setMask(QRegion(r))

    # -- painting --------------------------------------------------------
    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setOpacity(self._alpha)
        rect = self._pill_rect()
        radius = min(rect.width(), rect.height()) / 2
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        command = self.mode == "command" and self.state not in ("idle", "speaking")
        tones = (("#ff9de2", "#e5c2ff", "#9f8bff") if command else
                 ("#91aeff", "#b0eeff", "#50ccff") if self.state == "speaking" else
                 ("#39e2be", "#bcffff", "#859bff"))
        self._tones = tones
        base = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        base.setColorAt(0, QColor(31, 34, 48, 250))
        base.setColorAt(1, QColor(10, 12, 22, 251))
        p.fillPath(path, base)
        edge = QLinearGradient(rect.topLeft(), rect.bottomRight())
        active = self.state != "idle" and not self._message
        for i, value in enumerate(tones):
            tint = QColor(value)
            tint.setAlpha(int(100 + self._level * 100) if active else 66)
            edge.setColorAt(i / 2, tint)
        p.setPen(QPen(edge, 1.1))
        p.drawPath(path)

        tw, th, _ = self._target()
        # Fade content in only once the pill has nearly reached its size (and shape).
        off = abs(tw - self._w) + abs(th - self._h)
        content = max(0.0, min(1.0, 1 - off / 30)) if min(tw, th) > 20 else 0.0
        if content <= 0:
            return
        p.setOpacity(self._alpha * content)
        if self._dragging:
            self._draw_text(p, rect, DRAG_TEXT, FG)
        elif self._message:
            self._draw_text(p, rect, self._message, ERROR_TEXT if self._message_error else FG)
        elif self.state == "listening":
            inner = rect
            if self.locked:
                self._draw_cancel(p, self._cancel_rect(rect))
                self._draw_stop(p, self._stop_rect(rect))
                inner = rect.adjusted(0, 34, 0, -34) if self.vertical else rect.adjusted(34, 0, -34, 0)
            self._draw_bars(p, inner)
        elif self.state == "transcribing":
            self._draw_shimmer(p, rect)
        elif self.state == "speaking":
            self._draw_round_button(p, self._speak_pause_rect(rect))
            if self.speak_paused:
                self._draw_play_icon(p, self._speak_pause_rect(rect))
            else:
                self._draw_pause_icon(p, self._speak_pause_rect(rect))
            if self.speak_can_skip:
                self._draw_round_button(p, self._speak_skip_rect(rect))
                self._draw_skip_icon(p, self._speak_skip_rect(rect))
            self._draw_stop(p, self._stop_rect(rect))
            inner = self._speak_inner(rect)
            if self.speak_loading:
                self._draw_shimmer(p, inner)
            else:
                self._draw_bars(p, inner)
        elif self._hover:
            self._draw_text(p, rect, self.hint, QColor(255, 255, 255, 220))

    def _bar(self, rect: QRectF, i: int, size: float) -> QRectF:
        """Bar ``i`` of the meter: upright bars in a row, or flat bars in a column when vertical."""
        bw, gap = 2.65, 1.65
        offset = (i - N_BARS // 2) * (bw + gap)
        c = rect.center()
        if self.vertical:
            return QRectF(c.x() - size / 2, c.y() + offset - bw / 2, size, bw)
        return QRectF(c.x() + offset - bw / 2, c.y() - size / 2, bw, size)

    def _ink(self, rect: QRectF) -> QLinearGradient:
        ink = QLinearGradient(rect.topLeft(), rect.bottomLeft() if self.vertical else rect.topRight())
        for i, value in enumerate(self._tones):
            ink.setColorAt(i * .5, QColor(value))
        return ink

    def _draw_bars(self, p: QPainter, rect: QRectF) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._ink(rect))
        opacity = p.opacity()
        for i, v in enumerate(self._bars):
            bar = self._bar(rect, i, 2.65 + v * 22)
            if v > .12:
                p.setOpacity(opacity * .13 * v)
                p.drawRoundedRect(bar.adjusted(-2, -2, 2, 2), 3, 3)
            p.setOpacity(opacity * (.52 + min(.48, v * 1.6)))
            p.drawRoundedRect(bar, 1.33, 1.33)
        p.setOpacity(opacity)

    def _draw_shimmer(self, p: QPainter, rect: QRectF) -> None:
        # The signal folds into two continuous, counter-moving ribbons.
        phase = (time.monotonic() - self._t0) * 5.2
        c = rect.center()
        opacity = p.opacity()
        for layer in range(2):
            path = QPainterPath()
            for i in range(49):
                x = i / 48
                u = (x - .5) * 60
                v = 6 * math.sin(math.pi * x) * math.sin(2 * math.tau * x + (1 if layer else -1) * phase)
                point = QPointF(c.x() + v, c.y() + u) if self.vertical else QPointF(c.x() + u, c.y() + v)
                if i:
                    path.lineTo(point)
                else:
                    path.moveTo(point)
            p.setOpacity(opacity * (.50 if layer else 1.))
            p.setPen(QPen(self._ink(rect), 1.85, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawPath(path)
        p.setOpacity(opacity)

    def _draw_text(self, p: QPainter, rect: QRectF, text: str, color: QColor) -> None:
        p.setFont(self._font)
        p.setPen(color)
        visible = QFontMetricsF(self._font).elidedText(text, Qt.TextElideMode.ElideRight, max(1, rect.width() - 20))
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, visible)

    def _cancel_rect(self, rect: QRectF) -> QRectF:
        if self.vertical:  # top
            return QRectF(rect.center().x() - 11, rect.top() + 6, 22, 22)
        return QRectF(rect.left() + 6, rect.center().y() - 11, 22, 22)

    def _stop_rect(self, rect: QRectF) -> QRectF:
        if self.vertical:  # bottom
            return QRectF(rect.center().x() - 11, rect.bottom() - 28, 22, 22)
        return QRectF(rect.right() - 28, rect.center().y() - 11, 22, 22)

    # read-aloud controls: [pause] bars [skip] [stop]; upright on the side edges
    def _speak_pause_rect(self, rect: QRectF) -> QRectF:
        return self._cancel_rect(rect)  # the first slot

    def _speak_skip_rect(self, rect: QRectF) -> QRectF:
        stop = self._stop_rect(rect)
        return stop.translated(0, -26) if self.vertical else stop.translated(-26, 0)

    def _speak_inner(self, rect: QRectF) -> QRectF:
        end = 60 if self.speak_can_skip else 34
        return rect.adjusted(0, 34, 0, -end) if self.vertical else rect.adjusted(34, 0, -end, 0)

    def _draw_round_button(self, p: QPainter, r: QRectF) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 38))
        p.drawEllipse(r)

    def _draw_pause_icon(self, p: QPainter, r: QRectF) -> None:
        p.setBrush(FG)
        c = r.center()
        p.drawRoundedRect(QRectF(c.x() - 4, c.y() - 4.5, 2.8, 9), 1, 1)
        p.drawRoundedRect(QRectF(c.x() + 1.2, c.y() - 4.5, 2.8, 9), 1, 1)

    def _draw_play_icon(self, p: QPainter, r: QRectF) -> None:
        p.setBrush(FG)
        c = r.center()
        tri = QPainterPath()
        tri.moveTo(c.x() - 3, c.y() - 5)
        tri.lineTo(c.x() + 5, c.y())
        tri.lineTo(c.x() - 3, c.y() + 5)
        tri.closeSubpath()
        p.fillPath(tri, FG)

    def _draw_skip_icon(self, p: QPainter, r: QRectF) -> None:
        c = r.center()
        tri = QPainterPath()
        tri.moveTo(c.x() - 4.5, c.y() - 4.5)
        tri.lineTo(c.x() + 2, c.y())
        tri.lineTo(c.x() - 4.5, c.y() + 4.5)
        tri.closeSubpath()
        p.fillPath(tri, FG)
        p.setBrush(FG)
        p.drawRoundedRect(QRectF(c.x() + 2.4, c.y() - 4.5, 2.2, 9), 1, 1)

    def _draw_cancel(self, p: QPainter, r: QRectF) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 38))
        p.drawEllipse(r)
        pen = QPen(QColor(255, 255, 255, 210), 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        c, d = r.center(), 3.6
        p.drawLine(QPointF(c.x() - d, c.y() - d), QPointF(c.x() + d, c.y() + d))
        p.drawLine(QPointF(c.x() - d, c.y() + d), QPointF(c.x() + d, c.y() - d))

    def _draw_stop(self, p: QPainter, r: QRectF) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(STOP_RED)
        p.drawEllipse(r)
        p.setBrush(FG)
        s = 7.0
        p.drawRoundedRect(QRectF(r.center().x() - s / 2, r.center().y() - s / 2, s, s), 1.5, 1.5)

    # -- mouse -----------------------------------------------------------
    def enterEvent(self, _event) -> None:
        if self.state == "idle" and self.show_idle and not self._message:
            self._hover_until = time.monotonic() + 2.5
            self._hover = True
            self._ensure_running()

    def leaveEvent(self, _event) -> None:
        if self._hover:
            self._hover = False
            self._ensure_running()

    # A press becomes a drag once the mouse moves a few pixels; otherwise it's a click.
    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self._snap_anim.stop()
        self._press_global = event.globalPosition().toPoint()
        self._press_win = self.pos()
        self._press_local = event.position()

    def mouseMoveEvent(self, event) -> None:
        if self._press_global is None:
            return
        delta = event.globalPosition().toPoint() - self._press_global
        if not self._dragging:
            if delta.manhattanLength() < self.DRAG_THRESHOLD:
                return
            self._drag_check = time.monotonic() + .35
            self._dragging = True
            self._hover = False
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self._ensure_running()
        self.move(self._press_win + delta)

    def mouseReleaseEvent(self, event) -> None:
        if self._press_global is None:
            return
        self._press_global = None
        if self._dragging:
            self._end_drag()
            return
        self._click(self._press_local)

    def _end_drag(self) -> None:
        self._press_global = None
        self._dragging = False
        self.unsetCursor()
        self._snap()

    def _click(self, pos: QPointF) -> None:
        if self._message:
            self._message = None
            self._ensure_running()
            return
        rect = self._pill_rect()
        if self.state == "idle" and rect.adjusted(-6, -6, 6, 6).contains(pos):
            self._hover = False
            self.idle_clicked.emit()
        elif self.state == "transcribing" and rect.adjusted(-6, -6, 6, 6).contains(pos):
            self.transcribing_clicked.emit()
        elif self.state == "listening" and self.locked:
            if self._cancel_rect(rect).adjusted(-4, -4, 4, 4).contains(pos):
                self.cancel_clicked.emit()
            elif self._stop_rect(rect).adjusted(-4, -4, 4, 4).contains(pos):
                self.stop_clicked.emit()
        elif self.state == "speaking":
            hit = lambda r: r.adjusted(-3, -3, 3, 3).contains(pos)  # noqa: E731
            if hit(self._speak_pause_rect(rect)):
                self.speak_pause_clicked.emit()
            elif self.speak_can_skip and hit(self._speak_skip_rect(rect)):
                self.speak_skip_clicked.emit()
            elif hit(self._stop_rect(rect)):
                self.speak_stop_clicked.emit()

    def _snap(self) -> None:
        """Slide to the nearest snap position on the screen the pill was dropped on."""
        pill_center = QPointF(self.mapToGlobal(self._pill_rect().center().toPoint()))
        screen = self._screen_at(pill_center.toPoint())
        if screen is None:
            return
        area = screen.availableGeometry()
        points = self._anchor_points(area)
        anchor = min(points, key=lambda a: (points[a] - pill_center).manhattanLength())
        # Switching anchor changes where the pill sits inside the window; shift the window
        # so the pill doesn't jump, then animate it into place.
        old_top_left = self._pill_rect().topLeft()
        self.anchor = anchor
        new_top_left = self._pill_rect().topLeft()
        start = self.pos() + (old_top_left - new_top_left).toPoint()
        self.move(start)
        self._snap_anim.setStartValue(start)
        self._snap_anim.setEndValue(self._window_pos(anchor, area))
        self._snap_anim.start()
        self._ensure_running()
        self.anchor_changed.emit(anchor)

    # -- platform --------------------------------------------------------
    def _apply_platform_tweaks(self) -> None:
        if sys.platform != "darwin" or self._mac_tweaked:
            return
        self._mac_tweaked = True
        # winId() is only an NSView* on the real macOS ("cocoa") platform; treating any other
        # handle (offscreen, minimal) as one crashes the process outright.
        if QGuiApplication.platformName() != "cocoa":
            return
        try:
            import objc
            from AppKit import (NSStatusWindowLevel, NSWindowCollectionBehaviorCanJoinAllSpaces,
                                NSWindowCollectionBehaviorFullScreenAuxiliary,
                                NSWindowCollectionBehaviorStationary)

            view = objc.objc_object(c_void_p=int(self.winId()))
            win = view.window()
            win.setHidesOnDeactivate_(False)
            win.setLevel_(NSStatusWindowLevel)
            win.setCollectionBehavior_(NSWindowCollectionBehaviorCanJoinAllSpaces
                                       | NSWindowCollectionBehaviorFullScreenAuxiliary
                                       | NSWindowCollectionBehaviorStationary)
        except Exception as exc:  # noqa: BLE001
            log.warning("macOS overlay tweaks failed: %s", exc)
