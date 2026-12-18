"""Export controls for the sidebar beside the video preview."""
from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from .encoder import AV1_PRESETS, BITS_PER_MB, PRESETS, TUNES, expression, plan
from .widgets import ComboBox, button, field, row


def display_size(mb):
    if mb < 1:
        return f"{mb * 1000:,.1f} KB"
    return f"{mb:,.2f} MB"


class Settings(QWidget):
    changed = Signal()

    def __init__(self, editor):
        super().__init__()
        # A click on empty space commits the active field just like Tab or Enter.
        self.setFocusPolicy(Qt.ClickFocus)
        self.editor = editor
        self.device = None
        self.target = field("Target size in MB", 100)
        self.auto_target = QCheckBox("Auto")
        self.auto_target.setAccessibleName("Automatic target size")
        self.auto_target.setToolTip("Estimate size from output dimensions, frame rate, duration and audio. "
                                    "Type a size to keep it fixed.")
        self.auto_target.toggled.connect(lambda: self.changed.emit())
        self.target.setToolTip("Target size in decimal MB (1 MB = 1,000,000 bytes). Actual size may vary.")
        self.target.textChanged.connect(lambda: self.auto_target.setChecked(False))
        self.fps = field("Frame rate", 100)
        self.speed = field("Playback speed", 100)
        self.audio_kbps = field("Audio bitrate per exported track", 100)
        self.audio = QCheckBox("Include audio")
        self.audio.setToolTip("Use the checkboxes beside the waveforms to choose tracks for playback and export.")
        self.audio.toggled.connect(self.toggle_audio)
        self.editor.timeline.audio_changed.connect(self.sync_audio)
        self.bitrate = QLabel()
        self.audio_size = QLabel()
        self.audio_size.setToolTip("The audio portion of the estimated file size is independent of video resolution.")
        self.codec, self.preset, self.tune = ComboBox(), ComboBox(), ComboBox()
        for label, key in zip(("H.264 (Compatibility)", "H.265 (Smaller files)", "AV1 (Smallest files)"), TUNES):
            self.codec.addItem(label, key)
        self.codec.currentIndexChanged.connect(self.encoder_options)
        self.preset.currentIndexChanged.connect(lambda: self.changed.emit())
        self.tune.currentIndexChanged.connect(lambda: self.changed.emit())
        for widget in [self.target, self.fps, self.speed, self.audio_kbps]:
            widget.textChanged.connect(lambda: self.changed.emit())
            widget.editingFinished.connect(lambda field=widget: self.commit_number(field))
        self.reset_advanced()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)
        layout.addWidget(self.panel("Target size", self.auto_target, [
            ("Approximate size", self.target, "MB"), ("Estimated video bitrate", self.bitrate, "")]))
        layout.addWidget(row(QLabel("Frame rate", objectName="heading"), None, self.fps, "fps",
                             button("Reset", self.reset_fps, "Restore the source frame rate"),
                             name="panel", margin=7))
        self.audio_panel = self.panel(self.audio, button("Reset", self.reset_audio), [
            ("Bitrate per track", self.audio_kbps, "kbps"), ("Estimated audio size", self.audio_size, "")])
        layout.addWidget(self.audio_panel)
        layout.addWidget(self.advanced_panel())
        layout.addStretch()

    def preferred_width(self):
        # Reserve space for the codec list even when Advanced options is closed.
        return max(306, self.sizeHint().width(),
                   self.codec.sizeHint().width() + self.fontMetrics().horizontalAdvance("Codec") + 58)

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
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 6, 10, 9)
        layout.setSpacing(6)
        if isinstance(title, str):
            title = QLabel(title, objectName="heading")
        layout.addWidget(row(title, None, control, name="head", margin=0))
        panel.body = QWidget()
        layout.addWidget(panel.body)
        grid = QGridLayout(panel.body)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        for i, (name, widget, unit) in enumerate(rows):
            grid.addWidget(QLabel(name), i, 0)
            grid.addWidget(widget, i, 1, 1, 1 if unit else 2, Qt.AlignRight)
            if unit:
                grid.addWidget(QLabel(unit, objectName="muted"), i, 2)
        grid.setColumnStretch(0, 1)
        return panel

    def advanced_panel(self):
        panel = QFrame(objectName="panel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 6, 10, 6)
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
        grid.setSpacing(6)
        grid.setColumnStretch(0, 1)
        for i, (name, widget) in enumerate([("Codec", self.codec), ("Preset", self.preset),
                                            ("Tune for", self.tune), ("Speed (×)", self.speed)]):
            grid.addWidget(QLabel(name), i, 0)
            grid.addWidget(widget, i, 1, Qt.AlignRight)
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
        tracks = self.editor.source.audio_tracks
        self.audio.setEnabled(bool(tracks))
        self.audio_kbps.setText(str(tracks[0].kbps if tracks else 128))
        self.last_selection = (0,) if tracks else ()
        self.editor.timeline.select_audio(self.last_selection)

    def toggle_audio(self, enabled):
        self.editor.timeline.select_audio(self.last_selection if enabled else ())

    def sync_audio(self):
        timeline = self.editor.timeline
        selected = timeline.selected_audio
        if selected:
            self.last_selection = selected
        total = len(timeline.audio_rows)
        with QSignalBlocker(self.audio):
            self.audio.setChecked(bool(selected))
            self.audio.setText(f"Include audio ({len(selected)}/{total})" if total > 1 else "Include audio")
        self.audio_kbps.setEnabled(bool(selected))
        self.audio_panel.body.setVisible(bool(selected))
        self.changed.emit()

    def reset_fps(self):
        self.fps.setText(f"{self.editor.source.fps:.10f}".rstrip("0").rstrip("."))

    def load(self):
        self.auto_target.setChecked(True)
        self.reset_audio()
        self.speed.setText("1")
        self.reset_fps()

    def validate(self):
        editor = self.editor
        self.bitrate.setText("—")
        self.audio_size.setText("—")
        if editor.errors:
            key = next(iter(editor.errors))
            raise ValueError(f"{key} — {editor.errors[key]}")
        target = None if self.auto_target.isChecked() else self.target.text()
        job = plan(editor.model, editor.cuts, target=target, fps=self.fps.text(),
                   speed=self.speed.text(), audio_kbps=self.audio_kbps.text(), audio_indices=editor.timeline.selected_audio,
                   codec=self.codec.currentData(), preset=self.preset.currentData(), tune=self.tune.currentData())
        if target is None:
            # Keep short clips readable without rounding their size down to 0 MB.
            decimals = 2 if job.target_mb >= 1 else 4 if job.target_mb >= .01 else 6
            with QSignalBlocker(self.target):
                self.target.setText(f"{job.target_mb:.{decimals}f}")
        self.bitrate.setText(f"{job.video_bps / 1000:,.1f} kbps")
        if job.audio_bps:
            self.audio_size.setText(display_size(job.audio_bps * job.duration / BITS_PER_MB))
        return job
