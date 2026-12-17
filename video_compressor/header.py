"""Shared Qt window frame with an integrated workspace header."""
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QRegion
from PySide6.QtWidgets import (QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QMainWindow, QSizePolicy, QVBoxLayout, QWidget)

from .widgets import button


class ElidedLabel(QLabel):
    def __init__(self, mode):
        super().__init__()
        self.mode = mode
        self.setTextFormat(Qt.PlainText)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setPen(self.palette().windowText().color())
            text = self.fontMetrics().elidedText(self.text(), self.mode, self.width())
            painter.drawText(self.rect(), Qt.AlignVCenter | Qt.AlignLeft, text)


def window_icon(action):
    pixmap = QPixmap(32, 32)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.transparent)
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor("#ededed"), 1.5))
        if action == "Close":
            painter.drawLine(QPointF(4, 4), QPointF(12, 12))
            painter.drawLine(QPointF(4, 12), QPointF(12, 4))
        elif action == "Minimize":
            painter.drawLine(QPointF(4, 12), QPointF(12, 12))
        elif action == "Maximize":
            painter.drawRect(QRectF(4, 4, 8, 8))
        else:
            painter.drawRect(QRectF(3, 6, 7, 7))
            painter.drawLine(6, 3, 13, 3)
            painter.drawLine(13, 3, 13, 10)
    return QIcon(pixmap)


class HeaderBar(QFrame):
    def __init__(self, window, tabs, choose, export, cancel):
        super().__init__(window, objectName="header")
        self.press = None
        self.drag_offset = None
        self.filename = ElidedLabel(Qt.ElideMiddle)
        self.filename.setObjectName("heading")
        self.fileinfo = ElidedLabel(Qt.ElideRight)
        self.fileinfo.setObjectName("muted")
        self.fileinfo.hide()
        self.setMinimumHeight(40)
        details = QVBoxLayout()
        details.setSpacing(0)
        details.addWidget(self.filename)
        details.addWidget(self.fileinfo)
        left = QHBoxLayout()
        left.setContentsMargins(0, 4, 0, 4)
        left.setSpacing(12)
        left.addWidget(choose)
        left.addLayout(details, 1)
        right = QHBoxLayout()
        right.setContentsMargins(0, 4, 0, 4)
        right.setSpacing(4)
        right.addStretch()
        right.addWidget(export)
        right.addWidget(cancel)
        self.divider = QFrame(objectName="divider")
        self.divider.setFixedSize(1, 20)
        right.addSpacing(4)
        right.addWidget(self.divider)
        right.addSpacing(4)
        self.minimize = self.control("Minimize", window.showMinimized)
        self.maximize = self.control("Maximize", self.toggle_maximized)
        self.close_button = self.control("Close", window.close)
        for control in (self.minimize, self.maximize, self.close_button):
            right.addWidget(control)
        window.installEventFilter(self)

        grid = QGridLayout(self)
        grid.setContentsMargins(10, 0, 8, 0)
        grid.setRowStretch(0, 1)
        grid.setHorizontalSpacing(12)
        grid.addLayout(left, 0, 0)
        grid.addWidget(tabs, 0, 1, Qt.AlignBottom)
        grid.addLayout(right, 0, 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(2, 1)

    @staticmethod
    def control(action, callback):
        widget = button("", callback, action)
        widget.setObjectName("windowControl")
        widget.setAccessibleName(action)
        widget.setFixedSize(30, 26)
        widget.setIcon(window_icon(action))
        return widget

    def toggle_maximized(self):
        window = self.window()
        if window.isMaximized():
            window.showNormal()
        else:
            window.showMaximized()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.WindowStateChange:
            action = "Restore" if obj.isMaximized() else "Maximize"
            self.maximize.setAccessibleName(action)
            self.maximize.setToolTip(action)
            self.maximize.setIcon(window_icon(action))
        return False

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.press = event.position()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.press is not None and event.buttons() & Qt.LeftButton:
            if (event.position() - self.press).manhattanLength() >= QApplication.startDragDistance():
                if not self.window().windowHandle().startSystemMove() and not self.window().isMaximized():
                    self.drag_offset = self.mapTo(self.window(), self.press)
                self.press = None
        if self.drag_offset is not None and event.buttons() & Qt.LeftButton:
            self.window().move((event.globalPosition() - self.drag_offset).toPoint())

    def mouseReleaseEvent(self, event):
        self.press = self.drag_offset = None

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.press = None
            self.toggle_maximized()
        else:
            super().mouseDoubleClickEvent(event)


class FramedWindow(QMainWindow):
    """Paint only the outer frame. Video playback never passes through a blur effect."""
    INSET = 13
    RADIUS = 9
    RESIZE_INSIDE = 6
    CORNER = 20

    def __init__(self):
        super().__init__()
        self.setWindowFlag(Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setMouseTracking(True)
        # A transparent rim passes mouse events to the window even where the
        # header, preview or footer would normally receive them first.
        self.rim = QWidget(self)
        self.rim.setMouseTracking(True)
        self.update_frame()

    def update_frame(self):
        inset = 0 if self.isMaximized() or self.isFullScreen() else self.INSET
        self.setContentsMargins(inset, inset, inset, inset)
        self.unsetCursor()
        self.resize_edge = Qt.Edge(0)
        self.update_rim()
        self.update()

    def update_rim(self):
        if not self.contentsMargins().left():
            self.rim.hide()
            return
        n = self.RESIZE_INSIDE
        self.interior = self.contentsRect().adjusted(n, n, -n, -n)
        self.rim.setGeometry(self.rect())
        self.rim.setMask(QRegion(self.rect()).subtracted(QRegion(self.interior)))
        self.rim.raise_()
        self.rim.show()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_rim()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange:
            self.update_frame()

    def paintEvent(self, event):
        face = self.contentsRect()
        with QPainter(self) as painter:
            if not self.contentsMargins().left() or face.adjusted(10, 10, -10, -10).contains(event.rect()):
                painter.fillRect(event.rect(), QColor("#222222"))
                return
            painter.setRenderHint(QPainter.Antialiasing)
            border = QRectF(face).adjusted(-.5, -.5, .5, .5)
            shadow = border.translated(0, 2)
            painter.setBrush(QColor(0, 0, 0, 100))
            for i, alpha in enumerate((90, 75, 58, 44, 32, 22, 14, 8, 4, 2), 1):
                painter.setPen(QColor(0, 0, 0, alpha))
                painter.drawRoundedRect(shadow.adjusted(-i, -i, i, i), self.RADIUS + i, self.RADIUS + i)
                painter.setBrush(Qt.NoBrush)
            painter.setPen(QColor("#585858"))
            painter.setBrush(QColor("#222222"))
            painter.drawRoundedRect(border, self.RADIUS, self.RADIUS)

    def edges_at(self, pos):
        area = self.contentsRect()
        edges = Qt.Edge(0)
        if self.contentsMargins().left() and not self.interior.contains(pos):
            if pos.x() < area.left() + self.CORNER:
                edges |= Qt.LeftEdge
            elif pos.x() > area.right() - self.CORNER:
                edges |= Qt.RightEdge
            if pos.y() < area.top() + self.CORNER:
                edges |= Qt.TopEdge
            elif pos.y() > area.bottom() - self.CORNER:
                edges |= Qt.BottomEdge
        return edges

    def mouseMoveEvent(self, event):
        if self.resize_edge and event.buttons() & Qt.LeftButton:
            delta = event.globalPosition().toPoint() - self.resize_start
            rect = self.resize_rect
            dx = min(delta.x(), rect.width() - self.minimumWidth())
            dy = min(delta.y(), rect.height() - self.minimumHeight())
            self.setGeometry(rect.adjusted(
                dx if self.resize_edge & Qt.LeftEdge else 0,
                dy if self.resize_edge & Qt.TopEdge else 0,
                delta.x() if self.resize_edge & Qt.RightEdge else 0,
                delta.y() if self.resize_edge & Qt.BottomEdge else 0))
            return
        edge = self.edges_at(event.position().toPoint())
        if edge in (Qt.TopEdge, Qt.BottomEdge):
            self.setCursor(Qt.SizeVerCursor)
        elif edge in (Qt.LeftEdge, Qt.RightEdge):
            self.setCursor(Qt.SizeHorCursor)
        elif edge in (Qt.TopEdge | Qt.LeftEdge, Qt.BottomEdge | Qt.RightEdge):
            self.setCursor(Qt.SizeFDiagCursor)
        elif edge:
            self.setCursor(Qt.SizeBDiagCursor)
        else:
            self.unsetCursor()

    def mousePressEvent(self, event):
        edge = self.edges_at(event.position().toPoint())
        if edge and event.button() == Qt.LeftButton:
            # Some Qt backends cannot initiate interactive window resizing.
            if not self.windowHandle().startSystemResize(edge):
                self.resize_edge = edge
                self.resize_start = event.globalPosition().toPoint()
                self.resize_rect = self.geometry()
        else:
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        self.resize_edge = Qt.Edge(0)
        super().mouseReleaseEvent(event)
