"""Application settings, separate from the current video's compression options."""
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QComboBox, QDialog, QFrame, QHeaderView, QLabel,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from .devices import CODECS
from .shortcuts import ACTIONS, DEFAULT_TEXT, Bindings, read_shortcuts, save_shortcuts
from .widgets import button, row


class Preferences(QDialog):
    def __init__(self, parent, devices, path, bindings):
        super().__init__(parent)
        self.devices = devices
        self.path = path
        self.bindings = bindings
        self.setWindowTitle("Settings")
        self.resize(575, 610)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        panel = QFrame(objectName="panel")
        render = QVBoxLayout(panel)
        render.addWidget(QLabel("Render device", objectName="heading"))
        self.device = QComboBox()
        self.device.setAccessibleName("Render device")
        self.device.currentIndexChanged.connect(self.device_hint)
        self.refresh = button("Rescan", devices.refresh, "Check available GPUs and codecs")
        controls = row(self.device, self.refresh, name="device", margin=0)
        controls.layout().setStretch(0, 1)
        render.addWidget(controls)
        self.hint = QLabel(objectName="muted", wordWrap=True)
        self.hint.setTextFormat(Qt.PlainText)
        render.addWidget(self.hint)
        layout.addWidget(panel)
        devices.changed.connect(self.populate_devices)
        self.populate_devices()
        if not devices.scanned:
            devices.refresh()

        self.open_file = button("Open shortcuts.txt", self.open_shortcuts, str(path))
        layout.addWidget(row(QLabel("Keyboard shortcuts", objectName="heading"), None,
                             button("Reload", self.reload, "Read shortcuts.txt again"),
                             self.open_file, name="head", margin=0))
        self.reference = QTreeWidget()
        self.reference.setAccessibleName("Keyboard shortcuts")
        self.reference.setStyleSheet("QTreeWidget::item {padding: 3px 8px;}")
        self.reference.setRootIsDecorated(False)
        self.reference.setHeaderHidden(True)
        self.reference.setColumnCount(2)
        self.reference.header().setStretchLastSection(False)
        self.reference.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.reference.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        layout.addWidget(self.reference, 1)
        self.help = QLabel("Alt+wheel zooms the timeline. Wheel pans it or zooms the preview. "
                           "Middle-drag pans either view. Shift-drag scales proportionally. "
                           "Time fields accept seconds or HH:MM:SS.mmm.", wordWrap=True, objectName="muted")
        layout.addWidget(self.help)
        self.warning = QLabel(wordWrap=True)
        self.warning.setTextFormat(Qt.PlainText)
        self.warning.setStyleSheet("color:#ffab91")
        layout.addWidget(self.warning)
        save = button("Save", self.accept)
        save.setObjectName("primary")
        save.setDefault(True)
        layout.addWidget(row(button("Restore default shortcuts", self.restore_defaults), None,
                             button("Cancel", self.reject), save, name="actions", margin=0))
        self.reload()

    def populate_devices(self):
        selected = self.device.currentData() if self.device.count() else self.devices.selected
        self.device.blockSignals(True)
        self.device.clear()
        self.device.addItem("CPU · Software encoding", "")
        for device in self.devices.available.values():
            self.device.addItem(device.label, device.identity)
        if selected and selected not in self.devices.available:
            self.device.addItem("Checking saved GPU…" if self.devices.scanning else "Unavailable GPU", selected)
        self.device.setCurrentIndex(self.device.findData(selected))
        self.device.blockSignals(False)
        self.refresh.setEnabled(not self.devices.scanning)
        self.device_hint()

    def device_hint(self):
        identity = self.device.currentData()
        device = self.devices.available.get(identity)
        if self.devices.scanning:
            hint = "Testing GPU encoders with FFmpeg…"
        elif identity and not device:
            hint = "This GPU is unavailable. Choose another device to export."
        elif device:
            codecs = " · ".join(CODECS[key] for key in device.codecs)
            hint = f"{codecs}    —    GPU encoding uses hardware defaults for preset and tune."
        elif self.devices.error:
            hint = f"GPU check failed — {self.devices.error}"
        elif not self.devices.available:
            hint = "FFmpeg found no usable GPU encoders. CPU encoding is available."
        else:
            hint = "H.264 · H.265 · AV1    —    Select a GPU above to use hardware encoding for exports."
        self.hint.setText(hint)

    def warn(self, message):
        self.warning.setText(message)
        self.warning.show()

    def reload(self):
        self.reset_pending = False
        self.original = None
        try:
            self.original = read_shortcuts(self.path)
            preview = Bindings(self.original)
        except (OSError, ValueError) as exc:
            self.warn(str(exc))
            self.populate_reference(self.bindings)
        else:
            self.warning.hide()
            self.populate_reference(preview)

    def restore_defaults(self):
        self.reset_pending = True
        self.populate_reference(Bindings())
        self.warn("Save will replace shortcuts.txt with the defaults. Click Reload to undo.")

    def populate_reference(self, bindings):
        self.reference.clear()
        for key, (title, _) in ACTIONS.items():
            item = QTreeWidgetItem([title, bindings.label(key) or "Disabled"])
            item.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
            self.reference.addTopLevelItem(item)

    def open_shortcuts(self):
        try:
            if not self.path.exists():
                save_shortcuts(self.path, DEFAULT_TEXT)
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.path))):
                self.warn(f"Could not open {self.path}")
        except OSError as exc:
            self.warn(str(exc))

    def accept(self):
        try:
            if self.original is not None:
                disk = read_shortcuts(self.path)
                if self.reset_pending:
                    if disk != self.original:
                        raise ValueError("The file changed on disk. Reload it before restoring defaults.")
                    save_shortcuts(self.path, DEFAULT_TEXT)
                    self.original = disk = DEFAULT_TEXT
                self.bindings = Bindings(disk)
            self.devices.choose(self.device.currentData())
        except (OSError, ValueError) as exc:
            self.warn(str(exc))
            return
        super().accept()
