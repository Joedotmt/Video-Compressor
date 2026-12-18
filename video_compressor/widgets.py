"""Common compact controls and the Archive Studio dark workspace palette."""
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPalette, QPen, QPixmap, QPolygonF
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QApplication, QComboBox, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QListView, QPushButton, QSizePolicy)


class ComboBox(QComboBox):
    """Keep Qt's keyboard and popup handling with a flat list and chevron."""

    def __init__(self):
        super().__init__()
        self.setView(QListView())
        self.view().setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.view().setMouseTracking(True)

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.translate(self.width() - 13, self.height() / 2)
            if self.view().isVisible():
                painter.rotate(180)
            painter.setPen(QPen(self.palette().text(), 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPolyline(QPolygonF([QPointF(-4, -2), QPointF(0, 2), QPointF(4, -2)]))


def transport_icon(path):
    # The same glyphs as the web transport, with a light foreground on all platforms.
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
           f'<path fill="#eee" d="{path}"/></svg>')
    pixmap = QPixmap(40, 40)
    pixmap.fill(Qt.transparent)
    with QPainter(pixmap) as painter:
        QSvgRenderer(svg.encode()).render(painter)
    return QIcon(pixmap)


def button(text, action, tip="", *, binding=None):
    widget = QPushButton(text)
    widget.clicked.connect(action)
    if binding:
        widget.setProperty("binding", binding)
    widget.setToolTip(tip)
    return widget


def field(name, width=92):
    widget = QLineEdit()
    # Let video drops reach the window even when the pointer is over a field.
    widget.setAcceptDrops(False)
    widget.setAccessibleName(name)
    widget.setFixedWidth(width)
    widget.setAlignment(Qt.AlignRight)
    widget.setMaxLength(256)
    widget.setToolTip(name)
    return widget


def row(*items, name="bar", margin=6, spacing=6):
    frame = QFrame(objectName=name)
    layout = QHBoxLayout(frame)
    layout.setContentsMargins(margin + 3, margin, margin + 3, margin)
    layout.setSpacing(spacing)
    for item in items:
        if item is None:
            layout.addStretch()
        elif isinstance(item, str):
            layout.addWidget(QLabel(item))
        else:
            layout.addWidget(item, 1 if item.sizePolicy().horizontalPolicy() == QSizePolicy.Ignored else 0)
    return frame


def flexible_label():
    label = QLabel()
    label.setTextFormat(Qt.PlainText)
    label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return label


def apply_theme(app: QApplication):
    # Match Archive Studio's Adobe preset, including the 3px control corners and tab stripe.
    app.setStyle("Fusion")
    palette = QPalette()
    for role, color in [(QPalette.Window, "#1b1b1b"), (QPalette.Base, "#2c2c2c"),
                        (QPalette.WindowText, "#dbdbdb"), (QPalette.Text, "#dbdbdb"),
                        (QPalette.Button, "#393939"), (QPalette.ButtonText, "#dbdbdb"),
                        (QPalette.Highlight, "#5681ff"), (QPalette.HighlightedText, "#ffffff"),
                        (QPalette.ToolTipBase, "#2c2c2c"), (QPalette.ToolTipText, "#f2f2f2")]:
        palette.setColor(role, QColor(color))
    for role in [QPalette.WindowText, QPalette.Text, QPalette.ButtonText]:
        palette.setColor(QPalette.Disabled, role, QColor("#828282"))
    app.setPalette(palette)
    app.setStyleSheet("""
        QFrame#bar, QFrame#panel {background:#222; border:1px solid #111;}
        QFrame#panel {border-radius:3px;}
        QFrame#strip {background:#222; border:1px solid #555; border-radius:4px;}
        QPushButton#drop {background:#222; border:2px dashed #555; border-radius:8px;}
        QPushButton#drop:hover, QPushButton#drop:focus {border-color:#5681ff;}
        QPushButton#drop:pressed {background:#292e3c;}
        QFrame#dropOverlay {background:rgba(17, 24, 44, 175); border:3px solid #5681ff;}
        QFrame#dropMessage {background:#222; border:1px solid #5681ff; border-radius:8px;}
        QLabel#muted {color:#afafaf;}
        QLabel#title {font-size:18px; font-weight:600; color:#f2f2f2;}
        QLabel#heading {font-weight:600; color:#f2f2f2;}
        QStackedWidget {background:#1b1b1b; border-bottom-left-radius:9px; border-bottom-right-radius:9px;}
        QFrame#header {border-bottom:1px solid #111;}
        QFrame#notification {background:#292929; border-bottom:1px solid #111;}
        QFrame#divider {background:#444;}
        QToolButton#advanced {color:#f2f2f2; font-weight:600; border:1px solid transparent;
                              border-radius:3px; padding:3px; text-align:left;}
        QToolButton#advanced:hover {background:#333;}
        QToolButton#advanced:focus {border-color:#5681ff;}
        QScrollArea#sidebar {background:#1b1b1b; border-left:1px solid #111;}
        QPushButton#windowControl {background:transparent; border-color:transparent; padding:0;}
        QPushButton#windowControl:hover {background:#444;}
        QPushButton#windowControl:pressed {background:#323232;}
        QPushButton#windowControl:focus {border-color:#5681ff;}
        QPushButton, QLineEdit, QComboBox {background:#393939; border:1px solid #444;
                      border-radius:3px; min-height:20px; padding:2px 9px;}
        QPushButton:hover {background:#444;}
        QPushButton:pressed, QPushButton:checked {background:#323232; border-color:#5681ff;}
        QPushButton#primary:enabled {background:#5681ff; color:white; border-color:#496dd8;}
        QPushButton#primary:enabled:hover {background:#668eff;}
        QLineEdit, QComboBox {background:#2c2c2c; padding:2px 6px;}
        QLineEdit:hover, QComboBox:hover {border-color:#6d6d6d;}
        QPushButton:focus, QLineEdit:focus, QComboBox:focus {border-color:#5681ff;}
        QToolButton#sidebarToggle {background:#252525; border:none; border-left:1px solid #111; padding:0;}
        QToolButton#sidebarToggle:hover, QToolButton#sidebarToggle:focus {background:#404040;}
        QToolButton#sidebarToggle:pressed {background:#333;}
        QPushButton#appMenu {padding:2px 6px;}
        QPushButton#appMenu::menu-indicator {image:none; width:0;}
        QFrame#trimBar {border-top:1px solid #111;}
        QFrame#trimBar QPushButton {padding:2px 6px;}
        ComboBox {background:#323232; padding:2px 6px 2px 8px; border-radius:4px;}
        ComboBox::drop-down {width:24px; border:none;}
        ComboBox::down-arrow {image:none;}
        ComboBox:hover, ComboBox:on {background:#393939; border-color:#686868;}
        ComboBox QAbstractItemView {background:#292929; border:1px solid #525252;
                                    padding:3px; outline:none; selection-background-color:#3e517c;}
        ComboBox QAbstractItemView::item {min-height:26px; padding:1px 7px; border-radius:3px;}
        ComboBox QAbstractItemView::item:hover {background:#414141;}
        ComboBox QAbstractItemView::item:selected {background:#3e517c; color:#fff;}
        QPushButton:disabled, QLineEdit:disabled, QComboBox:disabled {background:#222; color:#828282;}
        QProgressBar {background:#111; border:1px solid #111; border-radius:3px; text-align:center;}
        QProgressBar::chunk {background:#5681ff;}
        QMenu {background:#292929; border:1px solid #525252; padding:3px;}
        QMenu::item {padding:6px 24px 6px 10px; border-radius:3px;}
        QMenu::item:selected {background:#3e517c; color:#fff;}
        QToolTip {color:#f2f2f2; background:#2c2c2c; border:1px solid #555;}
    """)
