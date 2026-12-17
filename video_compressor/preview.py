"""Qt video surface with a source-pixel crop and an independent viewing transform."""
from PySide6.QtCore import QPointF, QRectF, Qt, Signal, QEvent
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtMultimedia import QVideoFrame
from PySide6.QtWidgets import QWidget

from .model import anchor, clamp


class Canvas(QWidget):
    edited = Signal()
    zoomed = Signal(float)
    selection = Signal(bool)
    pause = Signal()

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumHeight(190)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.grabGesture(Qt.PinchGesture)
        self.frame = QVideoFrame()
        self.options = QVideoFrame.PaintOptions()
        self.options.aspectRatioMode = Qt.IgnoreAspectRatio
        self.model = None
        self.space = self.panned = False
        self.locked = False
        self.drag = None
        self.tool = "Crop"
        self.selected = True
        self.strip = None
        self.message = ""

    def reset(self, geometry):
        self.model = geometry
        self.frame = QVideoFrame()
        self.drag = None
        self.tool = "Crop"
        self.selected = True
        self.ratio = 0
        self.locked = False
        self.message = "Loading preview…"
        self.fit()

    def present(self, frame):
        if frame.isValid():
            self.frame = QVideoFrame(frame)
            self.message = ""
            self.update()

    def select(self, selected):
        self.selected = selected and self.tool != "Hand"
        self.selection.emit(self.selected)
        self.refresh()

    def fit(self):
        if not self.model:
            return
        self.fit_source = self.tool == "Crop"
        self.automatic = True
        self.auto_fit()
        self.refresh()

    def auto_fit(self):
        m, c = self.model, self.model.crop
        w, h = (m.source.width, m.source.height) if self.fit_source else (c.w, c.h)
        x, y = (0, 0) if self.fit_source else (c.x, c.y)
        self.scale = min((self.width() - 40) / (w * m.sx), (self.height() - 112) / (h * m.sy))
        self.scale = max(.0001, self.scale)
        self.origin = self.center() - QPointF((x + w / 2) * m.sx, (y + h / 2) * m.sy) * self.scale
        self.zoomed.emit(self.scale)

    def center(self):
        return QPointF(self.width() / 2, self.height() / 2)

    def refresh(self):
        if self.model and self.strip:
            rect = self.crop_rect()
            self.strip.adjustSize()
            self.strip.move(int(clamp(rect.left(), 6, max(6, self.width() - self.strip.width() - 6))),
                            int(clamp(rect.top() - self.strip.height() - 10, 4,
                                      self.height() - self.strip.height() - 4)))
        self.update()

    def resizeEvent(self, event):
        if self.model:
            if self.automatic:
                self.auto_fit()
            elif event.oldSize().isValid():
                diff = event.size() - event.oldSize()
                self.origin += QPointF(diff.width() / 2, diff.height() / 2)
            self.refresh()

    def zoom(self, value, point=None):
        if not self.model or self.drag:
            return
        point = point if point is not None else self.center()
        new = clamp(value, .0001, 64)
        self.origin = point + (self.origin - point) * (new / self.scale)
        self.automatic = False
        self.scale = new
        self.zoomed.emit(new)
        self.refresh()

    def wheelEvent(self, event):
        self.zoom(self.scale * 1.25 ** (event.angleDelta().y() / 120), event.position())

    def event(self, event):
        if event.type() == QEvent.Gesture and self.model:
            pinch = event.gesture(Qt.PinchGesture)
            if pinch:
                self.drag = None
                self.zoom(self.scale * pinch.scaleFactor(), pinch.centerPoint())
                event.accept(pinch)
                return True
        return super().event(event)

    def crop_rect(self):
        m, c = self.model, self.model.crop
        sx, sy = self.scale * m.sx, self.scale * m.sy
        return QRectF(self.origin.x() + c.x * sx, self.origin.y() + c.y * sy, c.w * sx, c.h * sy)

    def handles(self):
        rect = self.crop_rect()
        for edge in ("nw", "ne", "sw", "se", "n", "s", "w", "e"):
            fx, fy = anchor(edge)
            yield edge, QPointF(rect.right() - rect.width() * fx, rect.bottom() - rect.height() * fy)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.fillRect(self.rect(), QColor("#101010"))
            if not self.model:
                return
            m = self.model
            box = self.crop_rect()
            stage = QRectF(self.origin.x(), self.origin.y(), m.source.width * self.scale * m.sx,
                           m.source.height * self.scale * m.sy)
            if self.tool == "Scale":
                reference = QRectF(box.x(), box.y(), m.source.width * self.scale, m.source.height * self.scale)
                p.fillRect(reference, QColor("#272727"))
                p.setPen(QPen(QColor("#777"), 1, Qt.DashLine))
                p.drawRect(reference)
            if self.frame.isValid():
                p.save()
                if self.tool != "Crop":
                    p.setClipRect(box)
                p.setRenderHint(QPainter.SmoothPixmapTransform, not self.drag)
                self.frame.paint(p, stage, self.options)
                p.restore()
            if self.tool != "Hand":
                if self.selected and self.tool == "Crop":
                    outside = QPainterPath()
                    outside.addRect(stage)
                    outside.addRect(box)
                    p.fillPath(outside, QColor(0, 0, 0, 125))
                p.setPen(QPen(QColor("#eeeeee" if self.selected else "#888888"), 1))
                p.drawRect(box)
                if self.selected:
                    p.setPen(QColor(255, 255, 255, 68))
                    for f in (1 / 3, 2 / 3):
                        x, y = box.left() + box.width() * f, box.top() + box.height() * f
                        p.drawLine(QPointF(x, box.top()), QPointF(x, box.bottom()))
                        p.drawLine(QPointF(box.left(), y), QPointF(box.right(), y))
                    p.setPen(QColor("#232323"))
                    p.setBrush(Qt.white)
                    for _, point in self.handles():
                        p.drawRect(QRectF(point.x() - 4, point.y() - 4, 8, 8))
            if self.message:
                p.setPen(Qt.white)
                p.drawText(self.rect().adjusted(20, 0, -20, 0), Qt.AlignCenter | Qt.TextWordWrap, self.message)

    def hit(self, point):
        if self.space or self.tool == "Hand":
            return "pan"
        if self.selected:
            for edge, pos in self.handles():
                if max(abs(point.x() - pos.x()), abs(point.y() - pos.y())) <= 8:
                    return edge
        return "move" if self.crop_rect().contains(point) else None

    def mousePressEvent(self, event):
        if event.button() not in (Qt.LeftButton, Qt.MiddleButton):
            return
        self.setFocus()
        self.start = event.position()
        edge = "pan" if event.button() == Qt.MiddleButton else self.hit(self.start)
        if edge == "pan":
            self.panned = True
            self.automatic = False
        elif not edge or not self.selected:
            self.select(bool(edge))
            return
        elif self.tool == "Scale" and edge == "move":
            return
        else:
            self.pause.emit()
        self.drag = edge
        self.initial_origin = QPointF(self.origin)
        self.original = self.model.crop
        self.original_size = self.model.size
        self.initial_box = self.crop_rect()

    def mouseMoveEvent(self, event):
        if not self.drag:
            edge = self.hit(event.position())
            cursor = {"pan": Qt.OpenHandCursor, "move": Qt.SizeAllCursor, "n": Qt.SizeVerCursor,
                      "s": Qt.SizeVerCursor, "w": Qt.SizeHorCursor, "e": Qt.SizeHorCursor,
                      "nw": Qt.SizeFDiagCursor, "se": Qt.SizeFDiagCursor,
                      "ne": Qt.SizeBDiagCursor, "sw": Qt.SizeBDiagCursor}
            self.setCursor(cursor.get(edge, Qt.ArrowCursor))
            return
        delta = event.position() - self.start
        if self.drag == "pan":
            self.origin = self.initial_origin + delta
            self.refresh()
            return
        m = self.model
        dx, dy = delta.x() / self.scale, delta.y() / self.scale
        if self.tool == "Scale":
            m.drag_scale(self.original_size, self.drag, dx, dy, self.locked or event.modifiers() & Qt.ShiftModifier)
            self.anchor_resize(self.initial_box, self.drag)
        else:
            m.crop = self.original.drag(self.drag, dx / m.sx, dy / m.sy, m.source, self.ratio)
        self.refresh()
        self.edited.emit()

    def anchor_resize(self, previous, edge="se"):
        self.automatic = False
        current = self.crop_rect()
        fx, fy = anchor(edge)
        self.origin += previous.topLeft() - current.topLeft() + QPointF(
            fx * (previous.width() - current.width()), fy * (previous.height() - current.height()))
        self.refresh()

    def mouseReleaseEvent(self, event):
        self.drag = None
        self.refresh()

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key_Escape:
            self.select(False)
        elif key in (Qt.Key_Return, Qt.Key_Enter):
            self.select(True)
        elif self.selected and key in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            n = 10 if event.modifiers() & Qt.ShiftModifier else 1
            dx = n * ((key == Qt.Key_Right) - (key == Qt.Key_Left))
            dy = n * ((key == Qt.Key_Down) - (key == Qt.Key_Up))
            m = self.model
            if self.tool == "Scale":
                box = self.crop_rect()
                m.drag_scale(m.size, "se", dx * 2, dy * 2, self.locked)
                self.anchor_resize(box)
            else:
                m.crop = m.crop.drag("move", dx, dy, m.source)
            self.refresh()
            self.edited.emit()
        else:
            super().keyPressEvent(event)
