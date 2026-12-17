"""One painted timeline with a frame-based playhead and a resizable navigator."""
import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from .model import clamp, nearest, timecode


class Timeline(QWidget):
    seek = Signal(int, bool)  # frame, final
    changed = Signal()
    gutter = 56

    def __init__(self):
        super().__init__()
        self.setFixedHeight(112)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName("Video timeline")
        self.setToolTip("Drag to scrub or move a segment. Middle-drag to pan. "
                        "Alt+wheel to zoom. Drag the ends of the bar below to resize the view.")
        self.source = None
        self.drag = None
        self.playhead = 0

    def reset(self, source, cuts):
        self.source, self.cuts = source, cuts
        self.playhead = 0
        self.drag = None
        self.zoom, self.offset = 1, 0
        self.update()

    @property
    def viewport(self):
        return max(1, self.width() - self.gutter - 8)

    @property
    def pps(self):
        return self.viewport * self.zoom * .9 / self.source.duration

    def x(self, frame):
        return self.gutter + self.source.seconds(frame) * self.pps - self.offset

    def at(self, x):
        return self.source.index((x - self.gutter + self.offset) / self.pps)

    def pan(self, offset):
        self.offset = clamp(offset, 0, self.viewport * (self.zoom - 1))
        self.update()

    def zoom_to(self, zoom, anchor=None, seconds=None):
        if not self.source:
            return
        if anchor is None:
            anchor = self.viewport / 2
            seconds = self.source.seconds(self.playhead)
        if seconds is None:
            seconds = (self.offset + anchor) / self.pps
        self.zoom = clamp(zoom, 1, 4096)
        self.pan(seconds * self.pps - anchor)

    def resizeEvent(self, event):
        if self.source and event.oldSize().width() > self.gutter + 8:
            self.pan(self.offset * self.viewport / (event.oldSize().width() - self.gutter - 8))

    def nav(self):
        w = max(38, self.viewport / self.zoom)
        fraction = self.offset / (self.viewport * (self.zoom - 1)) if self.zoom > 1 else 0
        return QRectF(self.gutter + fraction * (self.viewport - w), 92, w, 14)

    def paintEvent(self, event):
        if not self.source:
            return
        with QPainter(self) as p:
            p.fillRect(self.rect(), QColor("#1b1b1b"))
            p.fillRect(0, 0, self.gutter - 1, self.height(), QColor("#222222"))
            p.setPen(QColor("#afafaf"))
            p.drawText(0, 30, self.gutter, 52, Qt.AlignCenter, "Video")
            p.setClipRect(self.gutter, 0, self.viewport + 6, self.height())
            p.fillRect(self.gutter, 0, self.viewport + 6, 28, QColor("#222222"))
            self._ruler(p)
            p.fillRect(self.gutter, 34, max(0, min(self.viewport, int(self.x(self.source.frames)) - self.gutter)),
                       46, QColor("#373a40"))
            for i, segment in enumerate(self.cuts.ranges):
                left, right = self.x(segment.start), self.x(segment.end)
                if right < self.gutter or left > self.width():
                    continue
                selected = self.cuts.selected == i
                rect = QRectF(max(-12, left), 34, min(self.width() + 12, right) - max(-12, left), 46)
                p.fillRect(rect, QColor("#744348" if self.cuts.remove else "#345a92"))
                p.setPen(QPen(QColor("#b7cdff" if selected else "#88919c"), 2 if selected else 1))
                p.drawRect(rect)
                if rect.width() > 42:
                    p.setPen(Qt.white)
                    p.drawText(rect.adjusted(14, 0, -8, 0), Qt.AlignVCenter, str(i + 1))
                for x, direction in ((left, 1), (right, -1)):
                    if self.gutter <= x <= self.width():
                        w = min(9, max(2, (right - left) / 2))
                        p.fillRect(QRectF(x, 34, direction * w, 46).normalized(),
                                   QColor("#c1d5ff" if selected else "#9aa9bd"))
                        p.fillRect(QRectF(x + direction * w / 2, 50, 1, 14), QColor("#273648"))
            x = self.x(self.playhead)
            if self.gutter <= x <= self.width():
                p.setPen(QPen(QColor("#73b6ff"), 2))
                p.drawLine(QPointF(x, 23), QPointF(x, 85))
                p.setBrush(QColor("#73b6ff"))
                p.drawPolygon(QPolygonF([QPointF(x - 5, 20), QPointF(x + 5, 20), QPointF(x, 28)]))
            bar = self.nav()
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#606060"))
            p.drawRoundedRect(bar, 7, 7)
            for x in (bar.left() + 9, bar.right() - 9):
                p.fillRect(QRectF(x, 95, 2, 8), QColor("#d1d1d1"))

    def _ruler(self, p):
        font = p.font()
        font.setPointSizeF(max(8, font.pointSizeF() - 1))
        p.setFont(font)
        metrics = p.fontMetrics()
        gap = max(106, metrics.horizontalAdvance("00:00:00.000") + 16)
        target = gap / self.pps
        steps = sorted([n / self.source.fps for n in (1, 2, 5)] +
                       [.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800, 3600])
        step = next((s for s in steps if s >= target), math.ceil(target / 3600) * 3600)
        first = math.floor(self.offset / (step * self.pps))
        last = math.ceil((self.offset + self.viewport) / (step * self.pps))
        next_left = -math.inf
        for i in range(first, last + 1):
            t = i * step
            x = round(self.gutter + t * self.pps - self.offset)
            p.setPen(QColor("#afafaf" if t <= self.source.duration else "#757575"))
            # Zero extends entirely to the right of its tick. Keep subsequent
            # labels centered unless they need extra clearance from a neighbor.
            label = timecode(t)
            width = metrics.horizontalAdvance(label)
            left = max(next_left, x - width // 2 if i else x)
            p.drawText(left, 0, width + 2, 19, Qt.AlignLeft | Qt.AlignVCenter, label)
            next_left = left + width + 8
            for j in range(5):
                tick = round(x + j * step * self.pps / 5)
                p.drawLine(tick, 21 if not j else 25, tick, 28)

    def hit(self, pos):
        x, y = pos.x(), pos.y()
        if y >= 88:
            nav = self.nav()
            if abs(x - nav.left()) <= 12:
                return "left", None
            if abs(x - nav.right()) <= 12:
                return "right", None
            return "nav", None
        if 30 <= y <= 84:
            for i, s in enumerate(self.cuts.ranges):
                left, right = self.x(s.start), self.x(s.end)
                if left <= x < right:
                    if min(x - left, right - x) < min(10, (right - left) / 3):
                        return ("in" if x - left < right - x else "out"), i
                    return "segment", i
            return "track", None
        return "ruler", None

    def mousePressEvent(self, event):
        if not self.source or event.button() not in (Qt.LeftButton, Qt.MiddleButton):
            return
        self.setFocus()
        x = event.position().x()
        kind, i = self.hit(event.position())
        if event.button() == Qt.MiddleButton:
            kind = "pan"
        elif kind == "nav" and not self.nav().contains(event.position()):
            travel = self.viewport - self.nav().width()
            if travel:
                self.pan((x - self.gutter - self.nav().width() / 2) / travel *
                         self.viewport * (self.zoom - 1))
        elif i is not None or kind == "track":
            self.cuts.selected = i
            self.changed.emit()
            self.update()
        if kind in ("track", "ruler"):
            self.seek.emit(self.at(x), False)
        self.drag = kind
        self.start_x, self.start_offset = x, self.offset
        self.start_pps, self.start_nav = self.pps, self.nav()
        self.moved = False
        if i is not None:
            self.original = self.cuts.selection.end if kind == "out" else self.cuts.selection.start

    def mouseMoveEvent(self, event):
        if not self.source:
            return
        if not self.drag:
            kind, _ = self.hit(event.position())
            self.setCursor(Qt.SizeHorCursor if kind in ("in", "out", "left", "right")
                           else Qt.OpenHandCursor if kind in ("nav", "segment") else Qt.ArrowCursor)
            return
        x = event.position().x()
        dx = x - self.start_x
        if self.drag == "pan":
            self.pan(self.start_offset - dx)
        elif self.drag == "nav":
            travel = self.viewport - self.start_nav.width()
            if travel:
                self.pan(self.start_offset + dx * self.viewport * (self.zoom - 1) / travel)
        elif self.drag in ("left", "right"):
            domain = self.source.duration / .9
            span = self.viewport / self.start_pps
            left = self.start_offset / self.start_pps
            right = left + span
            delta = dx * span / self.start_nav.width()
            if self.drag == "left":
                left = clamp(left + delta, 0, right - domain / 4096)
            else:
                right = clamp(right + delta, left + domain / 4096, domain)
            self.zoom_to(domain / (right - left), 0, left)
        else:
            if x < self.gutter + 12:
                self.pan(self.offset - 12)
            if x > self.width() - 16:
                self.pan(self.offset + 12)
            if self.drag in ("track", "ruler"):
                self.seek.emit(self.at(x), False)
                return
            delta = dx + self.offset - self.start_offset
            if not self.moved and abs(delta) < 3:
                return
            self.moved = True
            frame = self.original + nearest(delta / self.pps * self.source.fps)
            i = self.cuts.selected
            if self.drag == "segment":
                self.cuts.move(i, frame)
            else:
                self.cuts.boundary(i, self.drag == "in", frame, drag=True)
            self.changed.emit()
            self.update()

    def mouseReleaseEvent(self, event):
        if self.drag in ("track", "ruler") or (self.drag == "segment" and not self.moved):
            self.seek.emit(self.at(event.position().x()), True)
        self.drag = None

    def mouseDoubleClickEvent(self, event):
        if event.position().y() >= 88:
            self.drag = None
            self.zoom_to(1)
        else:
            self.mousePressEvent(event)

    def wheelEvent(self, event):
        if not self.source or self.drag:
            return
        delta = event.angleDelta().y() or event.angleDelta().x()
        if event.modifiers() & Qt.AltModifier:
            self.zoom_to(self.zoom * (1.25 if delta > 0 else .8), event.position().x() - self.gutter)
        else:
            self.pan(self.offset - delta)
