"""Compression controls sharing export geometry with the editor."""
from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from .encoder import AV1_PRESETS, BITS_PER_MB, PRESETS, TUNES, expression, plan
from .model import timecode
from .widgets import button, field, row


def display_size(mb):
    if mb < 1:
        return f"{mb * 1024:,.1f} KB"
    return f"{mb:,.2f} MB"


class Settings(QWidget):
    changed = Signal()

    def __init__(self, editor):
        super().__init__()
        # A click on empty space commits the active field just like Tab or Enter.
        self.setFocusPolicy(Qt.ClickFocus)
        self.editor = editor
        self.device = None
        self.size_error = ""
        self.target = field("Target size in MB", 125)
        self.auto_target = QCheckBox("Auto")
        self.auto_target.setAccessibleName("Automatic target size")
        self.auto_target.setToolTip("Estimate size from output dimensions, frame rate, duration and audio. "
                                    "Type a size to keep it fixed.")
        self.auto_target.toggled.connect(lambda: self.changed.emit())
        self.target.setToolTip("Enter a fixed size in MB or enable Auto to follow your edits.")
        self.target.textChanged.connect(lambda: self.auto_target.setChecked(False))
        self.width_input = field("Output width", 125)
        self.height_input = field("Output height", 125)
        self.fps = field("Frame rate", 125)
        self.speed = field("Playback speed", 125)
        self.audio_kbps = field("Audio bitrate", 125)
        self.audio = QCheckBox("Include audio")
        self.audio.toggled.connect(self.audio_kbps.setEnabled)
        self.audio.toggled.connect(lambda: self.changed.emit())
        self.bitrate = QLabel()
        self.audio_size = QLabel()
        self.audio_size.setToolTip("The audio portion of the estimated file size is independent of video resolution.")
        self.output = QLabel()
        self.summary = QLabel()
        self.summary.setAlignment(Qt.AlignCenter)
        self.summary.setWordWrap(True)
        self.codec, self.preset, self.tune = QComboBox(), QComboBox(), QComboBox()
        for label, key in zip(("H.264 (Compatibility)", "H.265 (Smaller files)", "AV1 (Smallest files)"), TUNES):
            self.codec.addItem(label, key)
        self.codec.currentIndexChanged.connect(self.encoder_options)
        self.preset.currentIndexChanged.connect(lambda: self.changed.emit())
        self.tune.currentIndexChanged.connect(lambda: self.changed.emit())
        for widget in [self.target, self.fps, self.speed, self.audio_kbps]:
            widget.textChanged.connect(lambda: self.changed.emit())
            widget.editingFinished.connect(lambda field=widget: self.commit_number(field))
        for widget in [self.width_input, self.height_input]:
            widget.editingFinished.connect(self.apply_size)
        self.reset_advanced()
        grid = QGridLayout()
        grid.setSpacing(12)
        grid.addWidget(self.panel("Target size", self.auto_target, [
            ("Approximate size", self.target, "MB"), ("Estimated video bitrate", self.bitrate, "")]), 0, 1)
        grid.addWidget(self.panel("Audio", button("Reset", self.reset_audio), [
            ("", self.audio, ""), ("Audio bitrate", self.audio_kbps, "kbps"),
            ("Estimated audio size", self.audio_size, "")]), 1, 1)
        grid.addWidget(self.panel("Video", button("Reset", self.reset_video), [
            ("Width", self.width_input, "px"), ("Height", self.height_input, "px"),
            ("Frame rate", self.fps, "fps"), ("Output", self.output, "")]), 0, 0, 2, 1)
        grid.addWidget(self.advanced_panel(), 2, 0, 1, 2)
        for i in range(2):
            grid.setColumnStretch(i, 1)
        content = QWidget()
        content.setMaximumWidth(910)
        form = QVBoxLayout(content)
        form.addLayout(grid)
        form.addSpacing(8)
        form.addWidget(self.summary)
        form.addWidget(QLabel("Numeric fields accept arithmetic, including 1920/2 and 30000/1001.",
                              alignment=Qt.AlignCenter, objectName="muted"))
        layout = QHBoxLayout(self)
        layout.addWidget(content, alignment=Qt.AlignVCenter)

    @staticmethod
    def commit_number(field):
        text = field.text()
        if any(symbol in text for symbol in "+-*/()"):
            try:
                value = expression(text)
            except ValueError:
                return  # Keep invalid input visible for the existing validation message.
            field.setText(f"{value:.12f}".rstrip("0").rstrip("."))

    @staticmethod
    def panel(title, control, rows):
        panel = QFrame(objectName="panel")
        grid = QGridLayout(panel)
        grid.setContentsMargins(15, 10, 15, 16)
        grid.setSpacing(10)
        grid.addWidget(row(QLabel(title, objectName="heading"), None, control,
                           name="head", margin=0), 0, 0, 1, 3)
        for i, (name, widget, unit) in enumerate(rows, 1):
            grid.setRowStretch(i, 1)
            if name:
                grid.addWidget(QLabel(name), i, 0)
            grid.addWidget(widget, i, 1, 1, 1 if unit else 2, Qt.AlignRight)
            if unit:
                grid.addWidget(QLabel(unit, objectName="muted"), i, 2)
        grid.setColumnStretch(0, 1)
        return panel

    def advanced_panel(self):
        panel = QFrame(objectName="panel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(15, 8, 15, 8)
        self.advanced = QToolButton(text="Advanced options", checkable=True, objectName="advanced")
        self.advanced.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.advanced.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        reset = button("Reset", self.reset_advanced)
        header = QHBoxLayout()
        header.addWidget(self.advanced)
        header.addWidget(reset)
        layout.addLayout(header)
        body = QWidget()
        grid = QGridLayout(body)
        grid.setContentsMargins(0, 4, 0, 8)
        grid.setHorizontalSpacing(20)
        grid.setVerticalSpacing(10)
        for i, (name, widget) in enumerate([("Codec", self.codec), ("Encoding preset", self.preset),
                                            ("Tune for", self.tune), ("Playback speed (×)", self.speed)]):
            r, c = divmod(i, 2)
            grid.addWidget(QLabel(name), r, 2 * c)
            grid.addWidget(widget, r, 2 * c + 1, Qt.AlignRight)
        layout.addWidget(body)

        def expand(opened):
            self.advanced.setArrowType(Qt.DownArrow if opened else Qt.RightArrow)
            reset.setVisible(opened)
            body.setVisible(opened)

        self.advanced.toggled.connect(expand)
        expand(False)
        return panel

    def encoder_options(self):
        codec = self.codec.currentData()
        av1 = codec == "libaom-av1"
        self.preset.clear()
        for label, value in (AV1_PRESETS if av1 else PRESETS).items():
            self.preset.addItem(label, value)
        self.preset.setCurrentText("Balanced")
        self.tune.clear()
        self.tune.addItem("None", "")
        for value in TUNES[codec]:
            self.tune.addItem(value.capitalize(), value)
        self.set_device(self.device)
        self.changed.emit()

    def set_device(self, device):
        self.device = device
        self.preset.setEnabled(not device)
        self.tune.setEnabled(not device and self.codec.currentData() != "libaom-av1")
        hint = "GPU encoding uses hardware defaults." if device else ""
        self.preset.setToolTip(hint)
        self.tune.setToolTip(hint)

    def reset_advanced(self):
        self.codec.setCurrentIndex(0)
        self.encoder_options()
        self.speed.setText("1")

    def reset_audio(self):
        rate = self.editor.source.audio_kbps
        self.audio.setChecked(bool(rate))
        self.audio.setEnabled(bool(rate))
        self.audio_kbps.setEnabled(bool(rate))
        self.audio_kbps.setText(str(rate or 128))

    def reset_video(self):
        self.fps.setText(f"{self.editor.source.fps:.10f}".rstrip("0").rstrip("."))
        self.editor.reset_scale()
        self.sync_size()

    def load(self):
        self.auto_target.setChecked(True)
        self.reset_audio()
        self.speed.setText("1")
        self.fps.setText(f"{self.editor.source.fps:.10f}".rstrip("0").rstrip("."))
        self.sync_size()

    def apply_size(self):
        try:
            self.editor.resize_output(expression(self.width_input.text()), expression(self.height_input.text()))
            self.sync_size()
        except ValueError as exc:
            self.size_error = str(exc)
        self.changed.emit()

    def sync_size(self):
        self.size_error = ""
        w, h = self.editor.model.size
        self.width_input.setText(str(w))
        self.height_input.setText(str(h))

    def validate(self):
        editor = self.editor
        self.bitrate.setText("—")
        self.audio_size.setText("—")
        self.output.setText("—")
        self.summary.setText("")
        if editor.errors:
            key = next(iter(editor.errors))
            raise ValueError(f"{key} — {editor.errors[key]}")
        if self.size_error:
            raise ValueError(self.size_error)
        target = None if self.auto_target.isChecked() else self.target.text()
        job = plan(editor.model, editor.cuts, target=target, fps=self.fps.text(),
                   speed=self.speed.text(), audio_kbps=self.audio_kbps.text() if self.audio.isChecked() else None,
                   codec=self.codec.currentData(), preset=self.preset.currentData(), tune=self.tune.currentData())
        w, h = job.size
        if target is None:
            # Keep short clips readable without rounding their size down to 0 MB.
            decimals = 2 if job.target_mb >= 1 else 4 if job.target_mb >= .01 else 6
            with QSignalBlocker(self.target):
                self.target.setText(f"{job.target_mb:.{decimals}f}")
        self.bitrate.setText(f"{job.video_bps / 1000:,.1f} kbps")
        if job.audio_bps:
            self.audio_size.setText(display_size(job.audio_bps * job.duration / BITS_PER_MB))
        self.output.setText(f"{w} × {h}  ·  {job.fps:.5g} fps")
        crop = editor.model.crop
        info = [f"{timecode(job.duration)} output", f"Crop {crop.w} × {crop.h} at {crop.x}, {crop.y}"]
        if target is not None:
            info.append("Fixed size target")
        if editor.cuts.ranges:
            info.append(f"{len(job.ranges)} kept segment" + ("s" if len(job.ranges) != 1 else ""))
        if self.device:
            info.append(self.device.label)
        elif job.codec == "libaom-av1":
            info.append("AV1 encoding can be slow")
        self.summary.setText("    ·    ".join(info))
        return job
