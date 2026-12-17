"""Client-side header and compositor-managed move/resize on Linux."""
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QSizePolicy, QVBoxLayout, QWidget)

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
        self.custom_frame = bool(window.windowFlags() & Qt.FramelessWindowHint)
        self.press = None
        self.filename = ElidedLabel(Qt.ElideMiddle)
        self.filename.setObjectName("heading")
        self.fileinfo = ElidedLabel(Qt.ElideRight)
        self.fileinfo.setObjectName("muted")
        self.fileinfo.hide()
        self.setMinimumHeight(50)
        details = QVBoxLayout()
        details.setSpacing(0)
        details.addWidget(self.filename)
        details.addWidget(self.fileinfo)
        left = QHBoxLayout()
        left.setSpacing(12)
        left.addWidget(choose)
        left.addLayout(details, 1)
        right = QHBoxLayout()
        right.setSpacing(8)
        right.addStretch()
        right.addWidget(export)
        right.addWidget(cancel)
        if self.custom_frame:
            right.addSpacing(6)
            divider = QFrame(objectName="divider")
            divider.setFixedSize(1, 24)
            right.addWidget(divider)
            right.addSpacing(4)
            self.minimize = self.control("Minimize", window.showMinimized)
            self.maximize = self.control("Maximize", self.toggle_maximized)
            self.close_button = self.control("Close", window.close)
            for control in (self.minimize, self.maximize, self.close_button):
                right.addWidget(control)
            window.installEventFilter(self)

        grid = QGridLayout(self)
        grid.setContentsMargins(12, 8, 12, 8)
        grid.setHorizontalSpacing(12)
        grid.addLayout(left, 0, 0)
        grid.addWidget(tabs, 0, 1)
        grid.addLayout(right, 0, 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(2, 1)

    @staticmethod
    def control(action, callback):
        widget = button("", callback, action)
        widget.setObjectName("windowControl")
        widget.setAccessibleName(action)
        widget.setFixedSize(26, 26)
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
        if self.custom_frame and event.button() == Qt.LeftButton:
            self.press = event.position()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.press is not None and event.buttons() & Qt.LeftButton:
            if (event.position() - self.press).manhattanLength() >= QApplication.startDragDistance():
                self.press = None
                self.window().windowHandle().startSystemMove()

    def mouseReleaseEvent(self, event):
        self.press = None

    def mouseDoubleClickEvent(self, event):
        if self.custom_frame and event.button() == Qt.LeftButton:
            self.press = None
            self.toggle_maximized()
        else:
            super().mouseDoubleClickEvent(event)


class ResizeGrip(QWidget):
    """Thin input areas over the outside edges, independent of the child layouts."""
    def __init__(self, window, edge, cursor):
        super().__init__(window)
        self.edge = edge
        self.setCursor(cursor)
        window.installEventFilter(self)

    def eventFilter(self, window, event):
        if event.type() in (QEvent.Resize, QEvent.WindowStateChange, QEvent.Show):
            self.setVisible(not (window.isMaximized() or window.isFullScreen()))
            side = self.edge & (Qt.LeftEdge | Qt.RightEdge)
            end = self.edge & (Qt.TopEdge | Qt.BottomEdge)
            thickness = 9 if side and end else 5
            w, h = window.width(), window.height()
            x = w - thickness if side == Qt.RightEdge else 0 if side else 9
            y = h - thickness if end == Qt.BottomEdge else 0 if end else 9
            self.setGeometry(x, y, thickness if side else w - 18, thickness if end else h - 18)
            self.raise_()
        return False

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.window().windowHandle().startSystemResize(self.edge)


def install_resize_grips(window):
    for edge, cursor in (
        (Qt.TopEdge, Qt.SizeVerCursor), (Qt.BottomEdge, Qt.SizeVerCursor),
        (Qt.LeftEdge, Qt.SizeHorCursor), (Qt.RightEdge, Qt.SizeHorCursor),
        (Qt.TopEdge | Qt.LeftEdge, Qt.SizeFDiagCursor),
        (Qt.BottomEdge | Qt.RightEdge, Qt.SizeFDiagCursor),
        (Qt.TopEdge | Qt.RightEdge, Qt.SizeBDiagCursor),
        (Qt.BottomEdge | Qt.LeftEdge, Qt.SizeBDiagCursor),
    ):
        ResizeGrip(window, edge, cursor)
