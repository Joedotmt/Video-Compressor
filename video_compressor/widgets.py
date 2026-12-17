"""Common compact controls and the Archive Studio dark workspace palette."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QSizePolicy)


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
        QStackedWidget {background:#1b1b1b;}
        QFrame#header {border-bottom:1px solid #111;}
        QFrame#footer {border-top:1px solid #111;}
        QFrame#divider {background:#444;}
        QToolButton#advanced {color:#f2f2f2; font-weight:600; border:1px solid transparent;
                              border-radius:3px; padding:3px; text-align:left;}
        QToolButton#advanced:hover {background:#333;}
        QToolButton#advanced:focus {border-color:#5681ff;}
        QTabBar::tab {color:#afafaf; background:#222; border:1px solid #111;
                      border-bottom:0; border-radius:0; padding:4px 12px;}
        QTabBar::tab:hover {color:#f2f2f2; background:#2c2c2c;}
        QTabBar::tab:selected {color:#f2f2f2; background:#2c2c2c;
                               border-top:2px solid #5681ff; padding-top:3px;}
        QTabBar::tab:disabled {color:#828282;}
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
        QPushButton:disabled, QLineEdit:disabled, QComboBox:disabled {background:#222; color:#828282;}
        QProgressBar {background:#111; border:1px solid #111; border-radius:3px; text-align:center;}
        QProgressBar::chunk {background:#5681ff;}
        QMenu {background:#2c2c2c; border:1px solid #111;}
        QMenu::item {padding:5px 25px 5px 15px;}
        QMenu::item:selected {background:#5681ff;}
        QToolTip {color:#f2f2f2; background:#2c2c2c; border:1px solid #555;}
    """)
