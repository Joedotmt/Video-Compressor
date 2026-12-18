"""One painted timeline with a frame-based playhead and a resizable navigator."""
import math

from PySide6.QtCore import QLine, QPointF, QRectF, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QCheckBox, QScrollBar, QWidget

from .model import clamp, nearest, timecode
from .waveform import Waveform


class AudioRow(QCheckBox):
    """Include this track in playback and export, keeping its waveform visible."""

    def __init__(self, parent, track):
        super().__init__(parent)
        self.track = track
        self.waveform = None
        self.cache = None
        self.finished = False
        self.setFocusPolicy(Qt.TabFocus)
        self.setChecked(track.index == 0)
        name = track.title or track.language
        number = track.index + 1
        self.label = f"{number} · {name}" if name else f"Audio {number}"
        description = f"Play and export audio track {number}"
        if name:
            description += f" · {name}"
        self.setAccessibleName(description)
        self.setToolTip(f"{description} · {track.kbps} kbps")

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def refresh(self):
        self.cache = None
        self.parentWidget().update()

    def done(self):
        self.finished = True
        self.refresh()
        self.parentWidget().start_next_waveform()

    def stop(self):
        if self.waveform:
            self.waveform.close()
        self.hide()
        self.deleteLater()


class Timeline(QWidget):
    seek = Signal(int, bool)  # frame, final
    scrub_finished = Signal()
    changed = Signal()
    audio_changed = Signal()
    track_top = 34
    gap = 3

    def __init__(self):
        super().__init__()
        self.audio_rows = []
        self.gutter = 56
        self.track_scroll = QScrollBar(Qt.Vertical, self)
        self.track_scroll.setAccessibleName("Scroll audio tracks")
        self.track_scroll.setFocusPolicy(Qt.TabFocus)
        self.track_scroll.valueChanged.connect(self._position_rows)
        self.track_scroll.hide()
        self._layout_tracks()
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName("Video timeline")
        self.setToolTip("Drag the ruler or waveform to scrub. Drag video segments to move them. Middle-drag to pan. "
                        "Alt+wheel to zoom. Drag the ends of the bar below to resize the view.")
        self.source = None
        self.drag = None
        self.playhead = 0

    def reset(self, source, cuts, path=None):
        self.clear_audio()
        self.source, self.cuts = source, cuts
        self.playhead = 0
        self.drag = None
        self.zoom, self.offset = 1, 0
        self.path = path
        self.gutter = 56
        for track in source.audio_tracks:
            row = AudioRow(self, track)
            self.gutter = max(self.gutter, min(160, row.fontMetrics().horizontalAdvance(row.label) + 44))
            row.toggled.connect(self._audio_toggled)
            self.audio_rows.append(row)
        for row in self.audio_rows:
            text = row.fontMetrics().elidedText(row.label, Qt.ElideRight, self.gutter - 39)
            row.setText(text.replace("&", "&&"))
        self.track_scroll.setValue(0)
        self._layout_tracks()
        self.updateGeometry()
        self.update()
        self.next_track = 0
        if path is not None:
            # Limit parallel FFmpeg processes on sources with many tracks.
            for _ in range(min(3, len(self.audio_rows))):
                self.start_next_waveform()

    def start_next_waveform(self):
        if self.next_track < len(self.audio_rows):
            row = self.audio_rows[self.next_track]
            self.next_track += 1
            row.waveform = Waveform(row, self.source.duration)
            row.waveform.updated.connect(row.refresh)
            row.waveform.complete.connect(row.done)
            row.waveform.load(self.path, row.track.index)

    def clear_audio(self):
        rows, self.audio_rows = self.audio_rows, []
        self.visible_rows = []
        for row in rows:
            row.stop()

    @property
    def selected_audio(self):
        return tuple(row.track.index for row in self.audio_rows if row.isChecked())

    def select_audio(self, indices):
        for row in self.audio_rows:
            with QSignalBlocker(row):
                row.setChecked(row.track.index in indices)
        self._audio_toggled()

    def _audio_toggled(self):
        self.audio_changed.emit()
        self.update()

    def sizeHint(self):
        count = len(self.audio_rows)
        height = 112 if not count else 141 if count == 1 else 98 + min(4, count) * 35
        return QSize(0, height)

    def _layout_tracks(self):
        count = len(self.audio_rows)
        self.setMinimumHeight(141 if count else 112)
        self.setMaximumHeight(self.sizeHint().height())
        # Use shorter rows before introducing a scrollbar on small screens.
        compact = count > 1 and self.height() < 98 + min(count, 3) * 27
        self.video_bottom = 54 if compact else 66 if count else 80
        self.audio_top = self.video_bottom + self.gap
        self.track_bottom = self.height() - (26 if compact else 32)
        space = self.track_bottom - self.video_bottom
        row_height = max(21 if compact else 27, self.fontMetrics().height() + self.gap)
        visible = min(count, max(1, space // row_height))
        self.audio_height = space // max(visible, 1) - self.gap if count else 0
        self.track_scroll.setRange(0, count - visible)
        self.track_scroll.setPageStep(visible)
        self.track_scroll.setVisible(count > visible)
        self._position_rows()

    def _position_rows(self):
        width = self.track_scroll.sizeHint().width()
        self.track_scroll.setGeometry(self.width() - width, self.audio_top, width, self.track_bottom - self.audio_top)
        first = self.track_scroll.value()
        self.visible_rows = self.audio_rows[first:first + self.track_scroll.pageStep()]
        for i, row in enumerate(self.audio_rows):
            if row in self.visible_rows:
                y = self.audio_top + (i - first) * (self.audio_height + self.gap)
                row.setGeometry(9, y, self.gutter - 12, self.audio_height)
                row.show()
            else:
                row.hide()
        self.update()

    @property
    def viewport(self):
        return max(1, self.width() - self.gutter - (8 if self.track_scroll.isHidden() else self.track_scroll.width() + 4))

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
        old_width = event.oldSize().width() - (self.width() - self.viewport)
        self._layout_tracks()
        if self.source and old_width > 0:
            self.pan(self.offset * self.viewport / old_width)

    def nav(self):
        w = max(38, self.viewport / self.zoom)
        fraction = self.offset / (self.viewport * (self.zoom - 1)) if self.zoom > 1 else 0
        top = min(self.track_bottom + 12, self.height() - 18)
        return QRectF(self.gutter + fraction * (self.viewport - w), top, w, 14)

    def _draw_waveform(self, p, width, row):
        if width <= 0:
            return
        key = (width, self.audio_height, self.pps, self.offset)
        if row.cache is None or row.cache[0] != key:
            image = QPixmap(width, self.audio_height)
            image.fill(QColor("#213b39"))
            mid = self.audio_height // 2
            with QPainter(image) as wave:
                # Distinguish unprocessed audio from a decoded silent passage.
                seconds = row.waveform.decoded_seconds if row.waveform else 0
                ready = clamp(math.ceil(seconds * self.pps - self.offset), 0, width)
                wave.fillRect(ready, 0, width - ready, self.audio_height, QColor("#293233"))
                wave.setPen(QPen(QColor("#5c7072"), 1, Qt.DotLine))
                wave.drawLine(ready, mid, width, mid)
                wave.setPen(QColor("#46756c"))
                wave.drawLine(0, mid, ready, mid)
                wave.setPen(QColor("#73d4b8"))
                bars = []
                columns = row.waveform.columns(self.offset, self.pps, width) if row.waveform else ()
                for x, peak in enumerate(columns):
                    if peak:
                        height = max(1, round(peak * (mid - 2) / 255))
                        bars.append(QLine(x, mid - height, x, mid + height))
                if bars:
                    wave.drawLines(bars)
                if row.finished and not row.waveform.levels[0]:
                    wave.setPen(QColor("#bdbdbd"))
                    wave.drawText(image.rect(), Qt.AlignCenter, "Waveform unavailable")
            row.cache = (key, image)
        if not row.isChecked():
            p.setOpacity(.64)
        p.drawPixmap(self.gutter, row.y(), row.cache[1])
        p.setOpacity(1)

    def paintEvent(self, event):
        if not self.source:
            return
        with QPainter(self) as p:
            p.fillRect(self.rect(), QColor("#1b1b1b"))
            p.fillRect(0, 0, self.gutter - 1, self.height(), QColor("#222222"))
            p.setPen(QColor("#afafaf"))
            video_height = self.video_bottom - self.track_top
            p.drawText(0, self.track_top, self.gutter, video_height, Qt.AlignCenter, "Video")
            if self.audio_rows:
                p.drawText(0, 0, self.gutter, 28, Qt.AlignCenter, "Include")
            p.setClipRect(self.gutter, 0, self.viewport + 6, self.height())
            p.fillRect(self.gutter, 0, self.viewport + 6, 28, QColor("#222222"))
            self._ruler(p)
            width = max(0, min(self.viewport, math.ceil(self.x(self.source.frames)) - self.gutter))
            p.fillRect(self.gutter, self.track_top, width, video_height, QColor("#373a40"))
            for row in self.visible_rows:
                self._draw_waveform(p, width, row)
            for i, segment in enumerate(self.cuts.ranges):
                left, right = self.x(segment.start), self.x(segment.end)
                if right < self.gutter or left > self.width():
                    continue
                selected = self.cuts.selected == i
                rect = QRectF(max(-12, left), self.track_top,
                              min(self.width() + 12, right) - max(-12, left), video_height)
                p.fillRect(rect, QColor("#744348" if self.cuts.remove else "#345a92"))
                tint = QColor(201, 69, 76, 80) if self.cuts.remove else QColor(68, 128, 232, 65)
                for row in self.visible_rows:
                    p.fillRect(QRectF(rect.left(), row.y(), rect.width(), self.audio_height), tint)
                p.setPen(QPen(QColor("#b7cdff" if selected else "#88919c"), 2 if selected else 1))
                p.drawRect(rect)
                if rect.width() > 42:
                    p.setPen(Qt.white)
                    p.drawText(rect.adjusted(14, 0, -8, 0), Qt.AlignVCenter, str(i + 1))
                for x, direction in ((left, 1), (right, -1)):
                    if self.gutter <= x <= self.width():
                        w = min(9, max(2, (right - left) / 2))
                        p.fillRect(QRectF(x, self.track_top, direction * w, video_height).normalized(),
                                   QColor("#c1d5ff" if selected else "#9aa9bd"))
                        p.fillRect(QRectF(x + direction * w / 2, rect.center().y() - 7, 1, 14), QColor("#273648"))
            x = self.x(self.playhead)
            if self.gutter <= x <= self.width():
                p.setPen(QPen(QColor("#73b6ff"), 2))
                p.drawLine(QPointF(x, 23), QPointF(x, self.track_bottom + 5))
                p.setBrush(QColor("#73b6ff"))
                p.drawPolygon(QPolygonF([QPointF(x - 5, 20), QPointF(x + 5, 20), QPointF(x, 28)]))
            bar = self.nav()
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#606060"))
            p.drawRoundedRect(bar, 7, 7)
            for x in (bar.left() + 9, bar.right() - 9):
                p.fillRect(QRectF(x, bar.top() + 3, 2, 8), QColor("#d1d1d1"))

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
        if y >= self.track_bottom + 8:
            nav = self.nav()
            if abs(x - nav.left()) <= 12:
                return "left", None
            if abs(x - nav.right()) <= 12:
                return "right", None
            return "nav", None
        if 30 <= y < self.audio_top:
            for i, s in enumerate(self.cuts.ranges):
                left, right = self.x(s.start), self.x(s.end)
                if left <= x < right:
                    if min(x - left, right - x) < min(10, (right - left) / 3):
                        return ("in" if x - left < right - x else "out"), i
                    return "segment", i
            return "track", None
        return "ruler", None

    @property
    def scrubbing(self):
        return self.drag in ("track", "ruler")

    def scrub(self, x):
        self.scrub_x = x
        self.seek.emit(self.at(x), False)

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
        self.drag = kind
        if self.scrubbing:
            self.scrub(x)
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
            if self.scrubbing:
                self.scrub(x)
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
        x = event.position().x()
        if self.scrubbing and x == self.scrub_x:
            # A shortcut may have stepped, zoomed or started playback since
            # the last mouse move. Only flush an outstanding preview seek.
            self.scrub_finished.emit()
        elif self.scrubbing or (self.drag == "segment" and not self.moved):
            self.seek.emit(self.at(x), True)
        self.drag = None

    def mouseDoubleClickEvent(self, event):
        if event.position().y() >= self.track_bottom + 8:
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
        elif event.position().x() < self.gutter and self.track_scroll.isVisible():
            self.track_scroll.wheelEvent(event)
        else:
            self.pan(self.offset - delta)
