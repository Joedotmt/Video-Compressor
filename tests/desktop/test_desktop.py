"""Offscreen interaction tests with a real FFmpeg, FFprobe, Qt player and save dialog."""
from array import array
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMimeData, QPoint, QPointF, QProcess, Qt, QTimer, QUrl
from PySide6.QtGui import (QDesktopServices, QDragEnterEvent, QDragLeaveEvent,
                           QDropEvent, QPainter, QPixmap)
from PySide6.QtMultimedia import QAudioBufferOutput, QAudioFormat, QMediaPlayer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (QApplication, QFileDialog, QLabel, QLineEdit, QPlainTextEdit,
                               QPushButton, QTabBar)

from video_compressor.__main__ import configure_file_picker
from video_compressor.devices import Device, RenderDevices
from video_compressor.encoder import command, ffmpeg
from video_compressor.model import AudioTrack, Crop, Cuts, Segment, Source
from video_compressor.preferences import Preferences
from video_compressor.settings import display_size
from video_compressor.shortcuts import Bindings, DEFAULT_TEXT
from video_compressor.timeline import Timeline
from video_compressor.widgets import apply_theme
from video_compressor.window import Window


def probe(path):
    data = subprocess.check_output([os.environ.get("FFPROBE", "ffprobe"), "-v", "error",
                                    "-show_streams", "-of", "json", str(path)])
    return json.loads(data)["streams"]


class QtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not QApplication.instance():
            # Only the automated dialog tests need Qt widgets they can type into.
            QApplication.setAttribute(Qt.AA_DontUseNativeDialogs)
        cls.app = QApplication.instance() or QApplication([])
        apply_theme(cls.app)


class TimelineTests(QtTests):
    def test_scrolling_audio_rows_keeps_hidden_selections(self):
        timeline = Timeline()
        self.addCleanup(timeline.close)
        tracks = tuple(AudioTrack(i, 128) for i in range(8))
        source = Source(640, 480, 25, 5, 1, tracks, "h264")
        timeline.reset(source, Cuts(source.frames))
        timeline.resize(900, timeline.sizeHint().height())
        timeline.show()
        self.assertTrue(timeline.track_scroll.isVisible())
        self.assertTrue(timeline.audio_rows[-1].isHidden())
        timeline.track_scroll.setValue(timeline.track_scroll.maximum())
        self.assertTrue(timeline.audio_rows[-1].isVisible())
        QTest.mouseClick(timeline.audio_rows[-1], Qt.LeftButton)
        self.assertEqual(timeline.selected_audio, (0, 7))
        timeline.reset(source, Cuts(source.frames))
        self.assertEqual(timeline.track_scroll.value(), 0)
        self.assertEqual(timeline.selected_audio, (0,))

    def test_waveform_failure_keeps_export_toggle(self):
        timeline = Timeline()
        source = Source(640, 480, 25, 5, 1, (AudioTrack(0, 128),), "h264")
        original_height = timeline.height()
        with patch("video_compressor.waveform.ffmpeg", return_value="/invalid/missing/ffmpeg"):
            timeline.reset(source, Cuts(source.frames), Path("clip.mp4"))
            QTest.qWait(100)
        self.assertTrue(timeline.audio_rows[0].finished)
        self.assertEqual(timeline.selected_audio, (0,))
        self.assertGreater(timeline.height(), original_height)
        self.assertEqual(timeline.hit(QPointF(250, 50)), ("track", None))

    def test_ruler_labels_clear_the_zero_timestamp(self):
        timeline = Timeline()
        source = Source(1920, 1080, 30, 36, 2, (AudioTrack(0, 128),), "h264")
        timeline.reset(source, Cuts(source.frames))
        timeline.resize(924, 112)
        surface = QPixmap(timeline.size())
        for size, zoom, offset in [(11, 1, 0), (14, 2, 0), (11, 5, 24), (12, 8, 400)]:
            with self.subTest(size=size, zoom=zoom, offset=offset), QPainter(surface) as painter:
                font = painter.font()
                font.setPointSize(size)
                painter.setFont(font)
                timeline.zoom_to(zoom, 0, 0)
                timeline.pan(offset)
                with patch.object(painter, "drawText") as draw:
                    timeline._ruler(painter)
                labels = [call.args for call in draw.call_args_list]
                self.assertGreater(len(labels), 1)
                if offset == 0:
                    self.assertEqual(labels[0][-1], "00:00:00.000")
                    self.assertEqual(labels[0][0], timeline.gutter)
                bounds = [painter.boundingRect(*args) for args in labels]
                for left, right in zip(bounds, bounds[1:]):
                    self.assertGreaterEqual(right.left() - left.right(), 6)


class HeaderTests(QtTests):
    def test_empty_window_and_clickable_drop_zone(self):
        window = Window()
        self.addCleanup(window.close)
        window.show()
        QTest.qWait(20)
        self.assertFalse(window.sidebar_toggle.isVisible())
        self.assertFalse(window.header.output.text())
        self.assertFalse(window.header.outputinfo.text())
        self.assertFalse(window.export_button.isVisible())
        self.assertFalse(window.header.divider.isVisible())
        self.assertTrue(window.open_button.isVisible())
        self.assertTrue(window.menu_button.isVisible())
        self.assertFalse(window.notification.isVisible())
        self.assertEqual(window.status.text(), "")
        zone = window.drop_zone
        self.assertFalse(zone.findChildren(QPushButton))
        self.assertGreater(zone.height(), 200)
        with patch.object(QFileDialog, "getOpenFileName", return_value=("", "")) as choose:
            for point in (QPoint(10, 10), zone.rect().center(), zone.rect().bottomRight() - QPoint(9, 9)):
                self.assertIs(window.childAt(zone.mapTo(window, point)), zone)
                QTest.mouseClick(zone, Qt.LeftButton, pos=point)
            self.assertEqual(choose.call_count, 3)
        window.busy("Reading video")
        self.assertTrue(window.notification.isVisible())
        self.assertTrue(window.bar.isVisible())
        window.finished(None, "Unreadable file")
        self.assertEqual(window.status.text(), "Unreadable file")
        self.assertFalse(window.bar.isVisible())
        window.dismiss.click()
        self.assertFalse(window.notification.isVisible())
        self.assertFalse(window.sidebar_toggle.isVisible())
        self.assertFalse(window.export_button.isVisible())

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux desktop integration")
    def test_gnome_picker_uses_portal(self):
        with patch.dict(os.environ, XDG_CURRENT_DESKTOP="GNOME", QT_QPA_PLATFORMTHEME="gtk3"):
            configure_file_picker()
            self.assertEqual(os.environ["QT_QPA_PLATFORMTHEME"], "xdgdesktopportal")

    def test_move_and_resize_when_system_actions_are_unavailable(self):
        window = Window()
        self.addCleanup(window.close)
        window.resize(900, 680)
        window.show()
        QTest.qWait(20)
        handle = window.windowHandle()
        origin = window.pos()
        with patch.object(handle, "startSystemMove", return_value=False):
            QTest.mousePress(window.header, Qt.LeftButton, pos=QPoint(160, 10))
            QTest.mouseMove(window.header, QPoint(190, 25))
            QTest.mouseRelease(window.header, Qt.LeftButton)
            self.assertEqual(window.pos(), origin + QPoint(30, 15))
        with patch.object(handle, "startSystemResize", return_value=False):
            size = window.size()
            start = QPoint(size.width() - 4, size.height() - 4)
            QTest.mousePress(window, Qt.LeftButton, pos=start)
            QTest.mouseMove(window, start - QPoint(20, 15))
            QTest.mouseRelease(window, Qt.LeftButton)
            self.assertEqual(window.width(), size.width() - 20)
            self.assertEqual(window.height(), size.height() - 15)

    def test_header_controls_and_resize(self):
        window = Window()
        self.addCleanup(window.close)
        window.show()
        QTest.qWait(20)
        header = window.header
        self.assertEqual(header.filename.text(), "")
        self.assertNotIn("Video Compressor", window.windowTitle())
        self.assertEqual(header.y(), 0)
        for widget in [window.menu_button, window.open_button, window.export_button]:
            self.assertTrue(header.isAncestorOf(widget))
        self.assertFalse(header.isAncestorOf(window.sidebar_toggle))
        handle = window.windowHandle()
        with patch.object(handle, "startSystemMove") as move:
            QTest.mousePress(header.filename, Qt.LeftButton, pos=QPoint(5, 6))
            QTest.mouseMove(header.filename, QPoint(45, 6))
            QTest.mouseRelease(header.filename, Qt.LeftButton, pos=QPoint(45, 6))
            move.assert_called_once()
        # The same transparent margin that carries the shadow provides resize targets.
        rect = window.contentsRect()
        self.assertGreater(rect.left(), 0)
        x, y = rect.center().x(), rect.center().y()
        with patch.object(handle, "startSystemResize") as resize:
            for px, side in [(2, Qt.LeftEdge), (x, Qt.Edge(0)), (window.width() - 2, Qt.RightEdge)]:
                for py, end in [(2, Qt.TopEdge), (y, Qt.Edge(0)), (window.height() - 2, Qt.BottomEdge)]:
                    if side or end:
                        QTest.mouseClick(window, Qt.LeftButton, pos=QPoint(px, py))
                        resize.assert_called_with(side | end)
            # A press just inside the visible edge should reach the frame even
            # when a child widget, such as the header, fills that area.
            for pos, edge, cursor in [
                (QPoint(rect.left() + 5, y), Qt.LeftEdge, Qt.SizeHorCursor),
                (QPoint(x, rect.top() + 4), Qt.TopEdge, Qt.SizeVerCursor),
                (QPoint(rect.right() - 3, rect.bottom() - 15), Qt.RightEdge | Qt.BottomEdge, Qt.SizeFDiagCursor),
                (QPoint(rect.left() + 15, rect.bottom() - 4), Qt.LeftEdge | Qt.BottomEdge, Qt.SizeBDiagCursor),
            ]:
                target = window.childAt(pos)
                local = target.mapFrom(window, pos)
                QTest.mouseMove(target, local)
                self.assertEqual(target.cursor().shape(), cursor)
                QTest.mouseClick(target, Qt.LeftButton, pos=local)
                resize.assert_called_with(edge)
            close = header.close_button
            self.assertIs(window.childAt(close.mapTo(window, close.rect().center())), close)
        frame = window.grab().toImage()

        def alpha(x, y):
            scale = frame.devicePixelRatio()
            return frame.pixelColor(round(x * scale), round(y * scale)).alpha()

        self.assertLess(alpha(rect.left(), rect.top()), 255)
        self.assertLess(alpha(rect.left(), rect.bottom()), 255)
        self.assertLess(alpha(rect.right(), rect.bottom()), 255)
        self.assertEqual(alpha(rect.left() - 1, y), 255)
        self.assertTrue(0 < alpha(x, rect.bottom() + 5) < alpha(x, rect.bottom() + 2) < 255)
        QTest.mouseDClick(header.filename, Qt.LeftButton)
        self.app.processEvents()
        self.assertTrue(window.isMaximized())
        self.assertEqual(window.contentsRect(), window.rect())
        self.assertFalse(window.edges_at(QPoint(2, 2)))
        self.assertFalse(window.rim.isVisible())
        self.assertEqual(header.maximize.accessibleName(), "Restore")
        header.maximize.click()
        self.app.processEvents()
        self.assertFalse(window.isMaximized())
        self.assertEqual(window.contentsRect().left(), rect.left())
        self.assertTrue(window.rim.isVisible())
        header.minimize.click()
        self.assertTrue(window.isMinimized())
        window.showNormal()
        header.close_button.click()
        self.assertFalse(window.isVisible())


class DesktopTests(QtTests):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tmp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.tmp.name)
        cls.source = cls.folder / "movie with spaces.mp4"
        cls.silent = cls.folder / "silent.mp4"
        subprocess.run([ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=25",
                        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100", "-t", "4",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", cls.source], check=True)
        subprocess.run([ffmpeg(), "-v", "error", "-i", cls.source, "-an", "-c:v", "copy", cls.silent], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def wait(self, condition, seconds=8):
        limit = time.monotonic() + seconds
        while not condition() and time.monotonic() < limit:
            QTest.qWait(15)
        self.assertTrue(condition(), self.w.logs.toPlainText())

    def setUp(self):
        self.config = self.folder / self._testMethodName
        self.w = Window(self.config)
        self.w.resize(1150, 795)
        self.w.show()
        self.w.open_file(self.source)
        self.wait(lambda: self.w.task is None)
        self.e = self.w.editor
        self.assertEqual(self.w.path, self.source)
        self.assertEqual(self.w.windowTitle(), self.source.name)
        self.assertEqual(self.w.header.filename.text(), self.source.name)
        self.wait(lambda: self.e.canvas.frame.isValid())

    def tearDown(self):
        if self.w.runner.busy:
            self.w.runner.cancel()
            self.wait(lambda: not self.w.runner.busy)
        self.w.close()
        self.w.deleteLater()
        QTest.qWait(10)

    def test_edit_shortcuts_from_settings(self):
        w, e = self.w, self.e
        w.devices.finished.emit([], "")
        e.timeline.setFocus()
        e.seek(25)
        opened = []

        def edit():
            dialog = self.app.activeModalWidget()
            opened.append(isinstance(dialog, Preferences))
            dialog.open_file.click()
            w.shortcuts_path.write_text("mark_in = K\nmark_out = Ctrl+L\nsettings = F2\nopen = \n")
            dialog.accept()
            if dialog.isVisible():
                dialog.reject()

        with patch.object(QDesktopServices, "openUrl", return_value=True) as launch:
            QTimer.singleShot(30, edit)
            QTest.keyClick(e.timeline, Qt.Key_F1)
            launch.assert_called_once_with(QUrl.fromLocalFile(str(w.shortcuts_path)))
        self.assertEqual(opened, [True])
        self.assertFalse(e.cuts.ranges)
        w.activateWindow()  # The offscreen plugin has no window manager to restore focus.
        self.wait(lambda: self.app.activeWindow() == w)
        e.timeline.setFocus()
        QTest.keyClick(e.timeline, Qt.Key_I)
        self.assertFalse(e.cuts.ranges)
        QTest.keyClick(e.timeline, Qt.Key_K)
        e.seek(75)
        QTest.keyClick(e.timeline, Qt.Key_L, Qt.ControlModifier)
        self.assertEqual(e.cuts.kept(), [(25, 75)])
        self.assertEqual(e.mark_in.text(), "Set In")
        self.assertEqual(e.mark_out.text(), "Set Out")
        self.assertEqual(e.mark_in.toolTip(), "Set In at playhead (K)")
        self.assertIn(e.bindings.label("mark_out"), e.mark_out.toolTip())
        self.assertFalse(w.shortcuts["open"].keys())
        self.assertEqual(w.shortcuts["settings"].keys()[0].toString(), "F2")
        e.crop_fields[2].setFocus()
        QTest.keyClick(e.crop_fields[2], Qt.Key_K)
        self.assertEqual(e.cuts.kept(), [(25, 75)])
        restored = Window(self.config)
        self.assertEqual(restored.editor.bindings.label("mark_in"), "K")
        restored.close()
        restored.deleteLater()

    def test_window_wide_drop_feedback_and_replacement(self):
        w = self.w
        self.assertTrue(w.sidebar.isVisible())
        self.assertTrue(w.export_button.isVisible())
        mime = QMimeData()
        header = QPointF(36, 25)

        def enter(point, url):
            mime.setUrls([url])
            event = QDragEnterEvent(point, Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
            self.app.sendEvent(w, event)
            return event.isAccepted()

        self.assertFalse(enter(header, QUrl("https://example.com/movie.mp4")))
        self.assertFalse(enter(header, QUrl.fromLocalFile(str(self.folder / "note.txt"))))
        self.assertFalse(w.drop_overlay.isVisible())
        url = QUrl.fromLocalFile(str(self.silent))
        self.assertTrue(enter(header, url))
        self.assertTrue(w.drop_overlay.isVisible())
        self.assertEqual(w.drop_overlay.geometry(), w.centralWidget().rect())
        self.assertEqual(w.drop_overlay.filename.text(), self.silent.name)
        self.app.sendEvent(w, QDragLeaveEvent())
        self.assertFalse(w.drop_overlay.isVisible())
        self.assertEqual(w.path, self.source)
        target = w.settings.target
        self.assertFalse(target.acceptDrops())
        pos = QPointF(target.mapTo(w, target.rect().center()))
        self.assertTrue(enter(pos, url))
        drop = QDropEvent(pos, Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
        self.app.sendEvent(w, drop)
        self.assertTrue(drop.isAccepted())
        self.assertFalse(w.drop_overlay.isVisible())
        self.assertFalse(enter(header, url))
        self.wait(lambda: w.task is None)
        self.assertEqual(w.path, self.silent)

    def test_live_scale_expressions_and_locked_ratio(self):
        e = self.e
        e.tool("Scale")
        e.lock.setChecked(True)
        width, height = e.scale_fields
        width.setFocus()
        width.selectAll()
        QTest.keyClicks(width, "160/")
        self.assertEqual(width.text(), "160/")
        self.assertFalse(e.scale_result.isVisible())
        QTest.keyClicks(width, "2")
        self.assertEqual(width.text(), "160/2")
        self.assertEqual(height.text(), "60")
        self.assertEqual(e.model.size, (80, 60))
        self.assertTrue(e.scale_result.isVisible())
        self.assertIn("80 × 60", e.scale_result.text())
        self.assertEqual(self.w.validate().size[0], 80)
        QTest.keyClick(width, Qt.Key_Return)
        self.assertEqual(width.text(), "80")
        self.assertFalse(e.scale_result.isVisible())
        height.setFocus()
        height.selectAll()
        QTest.keyClicks(height, "3*20")
        self.assertEqual(e.model.size, (80, 60))
        QTest.keyClicks(height, "/0")
        QTest.keyClick(height, Qt.Key_Return)
        self.assertIsNone(self.w.validate())
        self.assertEqual(height.text(), "3*20/0")

    def test_single_workspace_and_sidebar(self):
        w, e, s = self.w, self.e, self.w.settings
        self.assertIsNone(w.findChild(QTabBar))
        self.assertTrue(e.canvas.isVisible() and s.target.isVisible())
        self.assertTrue(e.isAncestorOf(s))
        self.assertEqual(e.timeline.width(), e.width())
        self.assertTrue(e.isAncestorOf(w.sidebar_toggle))
        self.assertLessEqual(w.sidebar_toggle.width(), 20)
        self.assertEqual(w.sidebar_toggle.x(), e.canvas.geometry().right() + 1)
        self.assertEqual(w.sidebar_toggle.height(), w.sidebar.height())
        self.assertEqual(w.sidebar_toggle.geometry().right() + 1, w.sidebar.x())
        self.assertFalse(w.notification.isVisible())
        self.assertEqual(w.status.text(), "")
        self.assertEqual(e.trim_bar.geometry().bottom(), e.height() - 1)
        self.assertEqual(w.pages.geometry().bottom(), w.centralWidget().height() - 1)
        for control in (e.mark_in, e.mark_out, e.mode, e.kept_only, e.inspector):
            self.assertTrue(e.trim_bar.isAncestorOf(control))
        self.assertEqual(set(s.findChildren(QLineEdit)), {s.fps, s.target, s.speed, s.audio_kbps})
        self.assertFalse(any("Numeric fields accept" in label.text() or "Crop 160" in label.text()
                             for label in w.findChildren(QLabel)))
        e.resize_output(80, 60)
        s.fps.setText("15")
        s.reset_fps()
        self.assertEqual(w.validate().size, (80, 60))
        self.assertEqual(w.validate().fps, e.source.fps)
        self.assertIn("80 × 60", w.header.outputinfo.text())
        self.assertIn("kbps video", w.header.output.text())
        self.assertTrue(w.header.outputinfo.alignment() & Qt.AlignRight)
        s.target.setText("1.5")
        e.seek(15)
        e.mark(True)
        before = w.validate()
        canvas_width = e.canvas.width()
        arrow = w.sidebar_toggle.icon().cacheKey()
        w.sidebar_toggle.click()
        self.app.processEvents()
        self.assertFalse(s.isVisible())
        self.assertTrue(w.sidebar_toggle.isVisible())
        self.assertEqual(w.sidebar_toggle.geometry().right(), e.width() - 1)
        self.assertNotEqual(arrow, w.sidebar_toggle.icon().cacheKey())
        self.assertGreater(e.canvas.width(), canvas_width)
        self.assertEqual(w.validate(), before)
        w.sidebar_toggle.click()
        self.app.processEvents()
        self.assertTrue(s.isVisible())
        self.assertEqual(w.validate(), before)

    def test_application_menu_and_mute_icon(self):
        w, e = self.w, self.e
        actions = w.menu_button.menu().actions()
        self.assertEqual([a.text() for a in actions], ["Processing Details", "Settings"])
        actions[0].trigger()
        self.assertTrue(w.log_dialog.isVisible())
        w.log_dialog.close()
        w.devices.finished.emit([], "")
        with patch.object(Preferences, "exec", return_value=0) as opened:
            actions[1].trigger()
            opened.assert_called_once()
        e.volume.setValue(42)
        icon = e.mute.icon().cacheKey()
        self.assertTrue(icon)
        self.assertEqual(e.mute.text(), "")
        e.mute.click()
        self.assertEqual(e.volume.value(), 0)
        self.assertNotEqual(e.mute.icon().cacheKey(), icon)
        self.assertEqual(e.mute.accessibleName(), "Unmute preview")
        e.mute.click()
        self.assertEqual(e.volume.value(), 42)
        self.assertEqual(e.mute.icon().cacheKey(), icon)

    def test_small_window_keeps_controls_accessible(self):
        w, e, s = self.w, self.e, self.w.settings
        w.resize(800, 600)
        s.advanced.click()
        QTest.qWait(20)
        self.assertTrue(e.canvas.rect().contains(e.crop_strip.geometry()))
        self.assertEqual(w.sidebar.horizontalScrollBar().maximum(), 0)
        self.assertGreater(w.sidebar.verticalScrollBar().maximum(), 0)
        viewport = w.sidebar.viewport()
        self.assertTrue(viewport.rect().contains(s.speed.mapTo(viewport, s.speed.rect().center())))
        e.tool("Scale")
        width = e.scale_fields[0]
        width.setFocus()
        width.selectAll()
        QTest.keyClicks(width, "160/2")
        self.assertTrue(e.canvas.rect().contains(e.scale_strip.geometry()))
        self.assertTrue(e.scale_result.isVisible())
        self.assertEqual(e.timeline.width(), e.width())
        e.seek(15)
        e.mark(True)
        self.app.processEvents()
        self.assertLessEqual(e.trim_bar.minimumSizeHint().width(), e.trim_bar.width())
        self.assertTrue(e.inspector.isVisible())
        self.assertFalse(e.boundaries[0].geometry().intersects(e.boundaries[1].geometry()))
        self.assertEqual(e.mode.currentText(), "Keep")
        e.mode.setCurrentIndex(1)
        w.resize(1200, 750)
        self.app.processEvents()
        self.assertEqual(e.mode.currentText(), "Remove marked")
        self.assertTrue(e.cuts.remove)
        self.assertEqual(e.mark_in.text(), "Set In")
        self.assertEqual(e.mark_out.text(), "Set Out")
        self.assertIn("I  /  Q", e.mark_in.toolTip())
        self.assertIn("O  /  W", e.mark_out.toolTip())

    def test_compression_background_commits_and_advanced_disclosure(self):
        s = self.w.settings
        self.assertFalse(s.codec.isVisible())
        self.assertTrue(s.advanced.isVisible())
        self.assertEqual(s.advanced.arrowType(), Qt.RightArrow)
        QTest.mouseClick(s.advanced, Qt.LeftButton)
        self.assertTrue(s.codec.isVisible())
        self.assertEqual(s.advanced.arrowType(), Qt.DownArrow)
        self.e.resize_output(80, 120)
        for field, formula, result in [(s.target, "1+2", "3"), (s.audio_kbps, "32*4", "128"),
                                       (s.fps, "100/4", "25"), (s.speed, "1+1", "2")]:
            field.setFocus()
            field.selectAll()
            QTest.keyClicks(field, formula)
            QTest.mouseClick(s, Qt.LeftButton, pos=QPoint(5, 5))
            self.assertEqual(field.text(), result)
            self.assertFalse(field.hasFocus())
        s.codec.setCurrentIndex(1)
        QTest.mouseClick(s.advanced, Qt.LeftButton)
        self.assertFalse(s.speed.isVisible())
        job = self.w.validate()
        self.assertEqual((job.size, job.speed, job.codec), ((80, 120), 2, "libx265"))
        s.fps.setFocus()
        s.fps.selectAll()
        QTest.keyClicks(s.fps, "160/0")
        QTest.mouseClick(s.bitrate, Qt.LeftButton)
        self.assertEqual(s.fps.text(), "160/0")
        self.assertIsNone(self.w.validate())

    def test_auto_size_follows_edits_until_size_is_entered(self):
        w, e, s = self.w, self.e, self.w.settings
        self.assertTrue(s.auto_target.isChecked())
        original_size, original_rate = float(s.target.text()), s.bitrate.text()
        e.resize_output(80, 60)
        self.wait(lambda: s.bitrate.text() != original_rate)
        self.assertLess(float(s.target.text()), original_size)
        self.assertIn("KB", w.header.outputinfo.text())
        self.assertNotIn("KB", w.status.text())
        s.target.setFocus()
        s.target.selectAll()
        QTest.keyClicks(s.target, "1/2")
        QTest.keyClick(s.target, Qt.Key_Return)
        self.assertFalse(s.auto_target.isChecked())
        fixed = w.validate()
        self.assertEqual(fixed.target_mb, .5)
        e.resize_output(40, 30)
        self.assertEqual(w.validate().video_bps, fixed.video_bps)
        self.assertEqual(s.target.text(), "0.5")
        self.assertFalse(s.auto_target.isChecked())
        s.auto_target.click()
        self.wait(lambda: float(s.target.text()) < original_size)
        self.assertTrue(s.auto_target.isChecked())
        s.target.setText("0.3")
        w.open_file(self.silent)
        self.wait(lambda: w.task is None)
        self.assertTrue(s.auto_target.isChecked())
        self.assertEqual(s.audio_size.text(), "—")

    def test_decimal_units_from_source_to_export(self):
        w, s = self.w, self.w.settings
        self.assertEqual(display_size(.5), "500.0 KB")
        self.assertEqual(display_size(1), "1.00 MB")
        self.assertEqual(self.e.source.size_mb, self.source.stat().st_size / 1_000_000)
        self.assertIn(f"{self.source.stat().st_size / 1000:.1f} KB", w.header.fileinfo.text())
        s.audio_kbps.setText("128")
        s.target.setText("0.1")
        job = w.validate()
        self.assertIn("100.0 KB", w.header.outputinfo.text())
        self.assertEqual(s.audio_size.text(), "64.0 KB")
        path = self.folder / "decimal.mp4"
        w.render(path, command(job, self.source), job.duration)
        self.wait(lambda: not w.task)
        self.assertEqual(w.output_path, path, w.logs.toPlainText())
        self.assertIn(f"{path.stat().st_size / 1000:.1f} KB", w.status.text())

    def test_tiny_auto_export_keeps_audio_separate(self):
        s = self.w.settings
        self.e.resize_output(5, 5)
        tiny = self.w.validate()
        self.assertEqual(tiny.size, (4, 4))
        self.assertIn("KB", s.audio_size.text())
        s.audio.setChecked(False)
        silent = self.w.validate()
        self.assertLess(silent.target_mb, tiny.target_mb)
        self.assertEqual(silent.video_bps, tiny.video_bps)
        self.assertGreater(float(s.target.text()), 0)
        self.assertLess(float(s.target.text()), .01)
        path = self.folder / "tiny.mp4"
        self.w.render(path, command(silent, self.source), silent.duration)
        self.wait(lambda: not self.w.task)
        self.assertEqual(self.w.output_path, path, self.w.logs.toPlainText())
        video, = probe(path)
        self.assertEqual((video["width"], video["height"]), silent.size)
        self.assertLess(path.stat().st_size, self.source.stat().st_size)

    def test_shortcut_file_validation_cancel_and_external_edits(self):
        w = self.w
        w.devices.finished.emit([], "")
        dialog = Preferences(w, w.devices, w.shortcuts_path, w.editor.bindings)
        dialog.show()
        self.assertIsNone(dialog.findChild(QPlainTextEdit))
        with patch.object(QDesktopServices, "openUrl", return_value=False):
            dialog.open_file.click()
        self.assertIn("Could not open", dialog.warning.text())
        self.assertEqual(w.shortcuts_path.read_text(), DEFAULT_TEXT)
        w.shortcuts_path.write_text("mark_in = O")
        dialog.accept()
        self.assertTrue(dialog.isVisible())
        self.assertIn("mark_out", dialog.warning.text())
        self.assertEqual(w.shortcuts_path.read_text(), "mark_in = O")
        w.shortcuts_path.write_text("mark_in = L")
        dialog.reload()
        self.assertFalse(dialog.warning.isVisible())
        dialog.restore_defaults()
        w.shortcuts_path.write_text("mark_in = K")
        dialog.accept()
        self.assertIn("changed on disk", dialog.warning.text())
        dialog.reject()
        self.assertEqual(w.shortcuts_path.read_text(), "mark_in = K")
        self.assertEqual(w.editor.bindings.label("mark_in"), "I  /  Q")
        other = Preferences(w, w.devices, w.shortcuts_path, w.editor.bindings)
        w.shortcuts_path.write_text("mark_in = M")
        other.accept()
        self.assertEqual(other.bindings.label("mark_in"), "M")

    def test_mark_in_and_out_while_scrubbing(self):
        e, t = self.e, self.e.timeline
        for y, start, end in [(12, Qt.Key_I, Qt.Key_O), (50, Qt.Key_K, Qt.Key_L)]:
            if y == 50:
                self.w.apply_bindings(Bindings("mark_in = K\nmark_out = L"))
            e.reset_trim()
            QTest.mousePress(t, Qt.LeftButton, pos=QPoint(round(t.x(5)), y))
            QTest.mouseMove(t, QPoint(round(t.x(25)), y))
            QTest.keyClick(t, start)
            self.assertEqual(e.cuts.kept(), [(25, 100)])
            QTest.mouseMove(t, QPoint(round(t.x(60)), y))
            QTest.keyClick(t, end)
            self.assertEqual(e.cuts.kept(), [(25, 60)])
            QTest.mouseRelease(t, Qt.LeftButton, pos=QPoint(round(t.x(80)), y))
            self.assertEqual(t.playhead, 80)
            self.assertEqual(e.cuts.kept(), [(25, 60)])
        # Moving a segment must never reassign its boundaries via a shortcut.
        center = QPoint(round(t.x(40)), 50)
        QTest.mousePress(t, Qt.LeftButton, pos=center)
        QTest.keyClick(t, Qt.Key_K)
        QTest.mouseRelease(t, Qt.LeftButton, pos=center)
        self.assertEqual(e.cuts.kept(), [(25, 60)])

    def test_shortcuts_during_playhead_drag(self):
        e, t = self.e, self.e.timeline
        for y in (12, 50, t.audio_top + 8):
            with self.subTest(y=y):
                e.reset_trim()
                e.seek(25)
                e.mark(True)
                e.seek(75)
                e.mark(False)
                QTest.mousePress(t, Qt.LeftButton, pos=QPoint(round(t.x(5)), y))
                point = QPoint(round(t.x(40)), y)
                QTest.mouseMove(t, point)
                self.assertTrue(t.scrubbing)
                self.assertEqual(e.cuts.selected, 0)
                QTest.keyClick(t, Qt.Key_S)
                self.assertEqual(e.cuts.ranges, [Segment(25, 40), Segment(40, 75)])
                QTest.keyClick(t, Qt.Key_Delete)
                self.assertEqual(e.cuts.ranges, [Segment(25, 40)])
                QTest.keyClick(t, Qt.Key_Comma)
                self.assertEqual(t.playhead, 39)
                QTest.keyClick(t, Qt.Key_Right)
                self.assertEqual(t.playhead, 64)
                QTest.keyClick(t, Qt.Key_Equal)
                self.assertEqual(t.zoom, 2)
                QTest.keyClick(t, Qt.Key_Backslash)
                self.assertEqual(t.zoom, 1)
                QTest.keyClick(t, Qt.Key_R)
                self.assertEqual(e.canvas.tool, "Scale")
                QTest.keyClick(e.canvas, Qt.Key_Escape)
                self.assertFalse(e.canvas.selected)
                QTest.mouseRelease(t, Qt.LeftButton, pos=point)
                self.assertIsNone(t.drag)
                self.assertEqual(t.playhead, 64)

        # A remapped command should also work, and releasing the pointer
        # should not undo playback started with Space during the drag.
        self.w.apply_bindings(Bindings("delete = K"))
        t.select_audio(())
        point = QPoint(round(t.x(30)), 12)
        QTest.mousePress(t, Qt.LeftButton, pos=point)
        QTest.keyClick(t, Qt.Key_K)
        self.assertFalse(e.cuts.ranges)
        QTest.keyClick(t, Qt.Key_Space)
        QTest.mouseRelease(t, Qt.LeftButton, pos=point)
        self.wait(lambda: t.playhead > 30)
        e.player.pause()

    def test_custom_pan_and_direction_shortcuts(self):
        w, e = self.w, self.e
        w.apply_bindings(Bindings("play = Ctrl+P\nright = L\nfast_right = Shift+L"))
        e.timeline.setFocus()
        QTest.keyClick(e.timeline, Qt.Key_L)
        self.assertEqual(e.timeline.playhead, 25)
        e.model.crop = Crop(10, 10, 80, 60)
        e.tool("Crop")
        QTest.keyClick(e.canvas, Qt.Key_L, Qt.ShiftModifier)
        self.assertEqual(e.model.crop.x, 20)
        self.assertEqual(e.timeline.playhead, 25)
        with patch.object(e, "play") as play:
            QTest.keyPress(e.canvas, Qt.Key_P, Qt.ControlModifier)
            self.assertTrue(e.canvas.space)
            e.canvas.panned = True
            QTest.keyRelease(e.canvas, Qt.Key_P)
            self.assertFalse(e.canvas.space)
            play.assert_not_called()
            QTest.keyClick(e.canvas, Qt.Key_P, Qt.ControlModifier)
            play.assert_called_once()

    def test_render_device_selection_and_codec_guard(self):
        w = self.w
        card = Device("slot-1", "GPU 1", "vaapi", "/dev/dri/renderD135", ("libx264", "libx265"))
        w.devices.finished.emit([card], "")
        dialog = Preferences(w, w.devices, w.shortcuts_path, w.editor.bindings)
        self.assertEqual(dialog.device.currentData(), "")
        dialog.device.setCurrentIndex(1)
        self.assertIn("H.265", dialog.hint.text())
        self.assertNotIn("AV1", dialog.hint.text())
        dialog.accept()
        self.assertEqual(RenderDevices(self.config).selected, card.identity)
        self.assertEqual(w.devices.current, card)
        self.assertFalse(w.settings.preset.isEnabled())
        self.assertFalse(w.settings.tune.isEnabled())
        path = self.folder / "gpu.mp4"
        with patch.object(w.runner, "render") as render:
            self.dialog(path)
            args = render.call_args.args[2]
            self.assertIn("h264_vaapi", args)
            self.assertIn(card.selector, args)
            self.assertNotIn("-preset", args)
            self.assertIn("format=nv12,hwupload", args[args.index("-vf") + 1])
            w.busy(None)
        w.settings.codec.setCurrentIndex(2)
        self.assertIsNone(w.validate())
        self.assertIn("AV1", w.status.text())
        self.assertFalse(w.export_button.isEnabled())
        w.devices.finished.emit([], "")
        self.assertIn("unavailable", w.status.text())
        w.devices.choose("")
        self.assertTrue(w.export_button.isEnabled())
        self.assertTrue(w.settings.preset.isEnabled())
        self.assertFalse(w.settings.tune.isEnabled())
        w.settings.codec.setCurrentIndex(0)
        self.assertTrue(w.settings.tune.isEnabled())

    def three_tracks(self):
        # A different default in the input must not override the first-track rule.
        path = self.folder / (self._testMethodName + ".mp4")
        tracks = [("Game", 330, .04), ("Chat", 550, .2), ("Mic", 880, .7)]
        args = [ffmpeg(), "-v", "error", "-i", self.silent]
        for _, frequency, amplitude in tracks:
            args += ["-f", "lavfi", "-i", f"aevalsrc={amplitude}*sin(2*PI*{frequency}*t):d=4:s=48000"]
        args += ["-map", "0:v", "-c:v", "copy", "-c:a", "aac", "-b:a", "96k"]
        for i, (name, _, _) in enumerate(tracks):
            args += ["-map", f"{i+1}:a", f"-metadata:s:a:{i}", f"handler_name={name}",
                     f"-disposition:a:{i}", "default" if i == 1 else "0"]
        subprocess.run([*args, path], check=True)
        return path, tracks

    def test_play_checked_tracks_on_original_and_proxy(self):
        path, tracks = self.three_tracks()
        w, e, t = self.w, self.e, self.e.timeline
        # Capture decoded audio from each Qt player without opening a sound device.
        fmt = QAudioFormat()
        fmt.setSampleFormat(QAudioFormat.Int16)
        fmt.setSampleRate(48000)
        fmt.setChannelCount(1)
        samples = {}

        def capture(player):
            if player.audioBufferOutput():
                return
            output = QAudioBufferOutput(fmt, player)
            samples[player] = array("h")
            output.audioBufferReceived.connect(
                lambda buf: samples[player].frombytes(bytes(buf.constData())) if buf.isValid() else None)
            player.setAudioBufferOutput(output)

        def check_sound(player, index):
            # Ignore the first 100 ms, including buffers queued before a live switch.
            self.wait(lambda: len(samples.get(player, ())) >= 14400)
            chunk = samples[player][-9600:]
            crossings = sum(a < 0 <= b for a, b in zip(chunk, chunk[1:]))
            self.assertAlmostEqual(crossings * 5, tracks[index][1], delta=12)

        with patch.object(e.audio, "attach_output", capture):
            capture(e.player)
            w.open_file(path)
            self.wait(lambda: not w.task and not e.loading)
            self.assertEqual(e.player.activeAudioTrack(), 0)
            t.audio_rows[2].click()
            e.play()
            check_sound(e.player, 0)
            check_sound(e.audio.extra[2], 2)
            self.assertEqual(e.audio.extra[2].activeVideoTrack(), -1)
            self.assertLess(abs(e.audio.extra[2].position() - e.player.position()), 100)
            t.audio_rows[0].click()
            self.assertFalse(e.audio.extra)
            self.assertEqual(e.player.activeAudioTrack(), 2)
            samples[e.player] = array("h")
            check_sound(e.player, 2)
            t.audio_rows[2].click()
            self.assertEqual(e.player.activeAudioTrack(), -1)
            self.assertTrue(e.player.isPlaying())
            self.assertFalse(w.settings.audio_panel.body.isVisible())
            self.assertTrue(w.settings.audio.isVisible())
            self.assertFalse(w.settings.audio_size.isVisible())
            self.assertFalse(w.settings.audio_kbps.isVisible())
            t.select_audio((1, 2))
            self.assertTrue(w.settings.audio_kbps.isVisible())
            e.seek(25)
            self.assertFalse(e.audio.extra[2].isPlaying())
            e.proxy.click()
            self.wait(lambda: not w.task and not e.loading)
            self.assertEqual(len(e.player.audioTracks()), 3)
            self.assertEqual(e.player.activeAudioTrack(), 1)
            samples[e.player] = array("h")
            e.play()
            check_sound(e.player, 1)
            check_sound(e.audio.extra[2], 2)
            self.assertGreater(e.audio.extra[2].position(), 1000)
            w.settings.audio.click()
            self.assertFalse(e.audio.extra)
            self.assertEqual(e.player.activeAudioTrack(), -1)
            self.assertFalse(e.audio.timer.isActive())
            e.player.pause()

    def test_multitrack_waveforms_and_exports(self):
        path, tracks = self.three_tracks()
        w, t, s = self.w, self.e.timeline, self.w.settings
        w.open_file(path)
        self.wait(lambda: w.task is None and all(row.finished for row in t.audio_rows))
        self.assertEqual([row.track.title for row in t.visible_rows], ["Game", "Chat", "Mic"])
        self.assertEqual(t.selected_audio, (0,))
        self.assertEqual(s.audio.text(), "Include audio (1/3)")
        for row, (_, _, amplitude) in zip(t.audio_rows, tracks):
            self.assertAlmostEqual(max(row.waveform.levels[0][500:1000]), 255 * amplitude**.5, delta=12)

        def verify_export(name, expected, duration):
            output = self.folder / name
            job = w.validate()
            w.render(output, command(job, path), job.duration)
            self.wait(lambda: not w.task)
            self.assertEqual(w.output_path, output, w.logs.toPlainText())
            video, *audio = probe(output)
            self.assertAlmostEqual(float(video["duration"]), duration, delta=.06)
            self.assertEqual(len(audio), len(expected))
            for i, index in enumerate(expected):
                title, frequency, _ = tracks[index]
                self.assertEqual(audio[i]["tags"]["handler_name"], title)
                self.assertEqual(audio[i]["disposition"]["default"], int(i == 0))
                self.assertAlmostEqual(float(audio[i]["duration"]), duration, delta=.06)
                # Check the tone itself, including after the concat and tempo filters.
                samples = subprocess.check_output([ffmpeg(), "-v", "error", "-i", output, "-map", f"0:a:{i}",
                                                   "-ac", "1", "-ar", "8000", "-f", "u8", "-"])[800:6400]
                crossings = sum(a < 128 <= b for a, b in zip(samples, samples[1:]))
                self.assertAlmostEqual(crossings * 8000 / len(samples), frequency, delta=10)

        first = w.validate()
        verify_export("default.mp4", [0], 4)
        QTest.mouseClick(t.audio_rows[2], Qt.LeftButton)
        self.assertEqual(t.selected_audio, (0, 2))
        self.assertEqual(s.audio.text(), "Include audio (2/3)")
        pair = w.validate()
        self.assertEqual(pair.audio_bps, 2 * first.audio_bps)
        self.assertEqual(pair.video_bps, first.video_bps)
        self.assertGreater(pair.target_mb, first.target_mb)
        s.audio.click()
        self.assertEqual(t.selected_audio, ())
        self.assertFalse(s.audio_kbps.isEnabled())
        s.audio.click()
        self.assertEqual(t.selected_audio, (0, 2))
        verify_export("nonconsecutive.mp4", [0, 2], 4)

        t.audio_rows[0].setFocus()
        QTest.keyClick(t.audio_rows[0], Qt.Key_Space)
        QTest.mouseClick(t.audio_rows[1], Qt.LeftButton)
        self.assertEqual(t.selected_audio, (1, 2))
        for frame, mark in [(0, True), (25, False), (50, True), (75, False)]:
            self.e.seek(frame)
            self.e.mark(mark)
        s.speed.setText("2")
        verify_export("cuts.mp4", [1, 2], 1)
        t.audio_rows[1].click()
        t.audio_rows[2].click()
        self.assertFalse(s.audio.isChecked())
        verify_export("no tracks.mp4", [], 1)
        s.reset_audio()
        self.assertEqual(t.selected_audio, (0,))

    def test_short_second_track_stays_aligned(self):
        path = self.folder / "late track.mkv"
        subprocess.run([ffmpeg(), "-v", "error", "-i", self.source, "-itsoffset", "1",
                        "-f", "lavfi", "-i", "sine=f=800:d=1", "-map", "0:v", "-map", "0:a", "-map", "1:a",
                        "-c", "copy", path], check=True)
        w = self.w
        w.open_file(path)
        self.wait(lambda: w.task is None and not self.e.loading)
        self.e.timeline.audio_rows[1].click()
        # If playback passes the end of the shorter track, seeking back
        # into the tone must start it again along with the video.
        def capture(player):
            if not player.audioBufferOutput():
                player.setAudioBufferOutput(QAudioBufferOutput(player))

        with patch.object(self.e.audio, "attach_output", capture):
            self.e.seek(42)
            self.e.play()
            extra = self.e.audio.extra[1]
            self.wait(lambda: extra.mediaStatus() == QMediaPlayer.EndOfMedia)
            self.e.seek(30)
            self.e.play()
            self.wait(lambda: extra.isPlaying() and 1200 <= extra.position() < 2000)
            self.e.player.pause()
        w.settings.speed.setText("2")

        def render_second_track(name):
            output = self.folder / name
            job = w.validate()
            w.render(output, command(job, path), job.duration)
            self.wait(lambda: not w.task)
            self.assertEqual(w.output_path, output, w.logs.toPlainText())
            audio = probe(output)[2]
            self.assertAlmostEqual(float(audio["start_time"]), 0, delta=.01)
            self.assertAlmostEqual(float(audio["duration"]), job.duration, delta=.06)
            return subprocess.check_output([ffmpeg(), "-v", "error", "-i", output, "-map", "0:a:1",
                                            "-ar", "8000", "-f", "u8", "-"])

        # At double speed the tone should sit between 0.5 and 1 second.
        samples = render_second_track("late fast.mp4")
        self.assertLess(max(samples[:3200]), 132)
        self.assertGreater(max(samples[4800:7200]), 138)
        self.assertLess(max(samples[8800:]), 132)
        self.e.seek(75)
        self.e.mark(True)
        self.assertLess(max(render_second_track("past end.mp4")), 132)

    def test_waveform_alignment_and_scrubbing_inside_segment(self):
        # A one-second tone starts at 1 s. The two channels would cancel in mono.
        path = self.folder / "delayed stereo.mkv"
        tone = "0.8*sin(2*PI*440*t)"
        subprocess.run([ffmpeg(), "-v", "error", "-i", self.silent, "-itsoffset", "1",
                        "-f", "lavfi", "-i", f"aevalsrc={tone}|-{tone}:d=1:s=48000",
                        "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "pcm_s16le", path], check=True)
        e, t = self.e, self.e.timeline
        self.w.open_file(path)
        self.wait(lambda: self.w.task is None and not e.loading)
        self.assertIsNotNone(t.audio_rows[0].waveform)
        self.wait(lambda: t.audio_rows[0].waveform.state() == QProcess.NotRunning)
        self.assertFalse(any(t.audio_rows[0].waveform.levels[0][:1000]))
        self.assertGreater(min(t.audio_rows[0].waveform.levels[0][1000:1999]), 200)
        center = t.audio_top + t.audio_height // 2
        for zoom, seconds in [(1, 0), (2, .25), (5, .7)]:
            t.zoom_to(zoom, 0, seconds)
            image = t.grab().toImage()
            ratio = image.devicePixelRatio()

            def color(frame):
                return image.pixelColor(round(t.x(frame) * ratio), round((center - 7) * ratio)).name()

            self.assertEqual(color(20), "#213b39")
            self.assertEqual(color(30), "#73d4b8")
        t.zoom_to(1)
        e.seek(25)
        e.mark(True)
        e.seek(50)
        e.mark(False)
        t.grab()
        cache = t.audio_rows[0].cache
        QTest.mousePress(t, Qt.LeftButton, pos=QPoint(round(t.x(34)), center))
        QTest.mouseMove(t, QPoint(round(t.x(42)), center))
        QTest.mouseRelease(t, Qt.LeftButton, pos=QPoint(round(t.x(42)), center))
        self.assertEqual(t.playhead, 42)
        self.assertEqual(e.cuts.kept(), [(25, 50)])
        self.assertEqual(t.hit(t.nav().center()), ("nav", None))
        e.toggle_mute()
        self.w.settings.audio.setChecked(False)
        t.grab()
        self.assertIs(t.audio_rows[0].cache, cache)

    def test_frame_stepping_and_final_scrub_position(self):
        e = self.e
        for index in (1, 25, 26, 24, 99):
            e.seek(index)
            self.wait(lambda: round(e.canvas.frame.startTime() * 25 / 1e6) == index)
        for index in range(10, 60):
            e.seek(index, False)
        self.assertTrue(e.seek_timer.isActive())
        e.seek(62, True)
        self.assertFalse(e.seek_timer.isActive())
        self.wait(lambda: round(e.canvas.frame.startTime() * 25 / 1e6) == 62)

    def test_selection_follows_playhead_and_new_shortcuts(self):
        e, t = self.e, self.e.timeline
        t.setFocus()
        for frame, key in [(5, Qt.Key_Q), (30, Qt.Key_W), (50, Qt.Key_I), (90, Qt.Key_O)]:
            e.seek(frame)
            QTest.keyClick(t, key)
        self.assertEqual(e.cuts.kept(), [(5, 30), (50, 90)])
        e.seek(15)
        self.assertEqual(e.label.text(), "Segment 1")
        QTest.keyClick(t, Qt.Key_S)
        self.assertEqual(e.cuts.selected, 1)
        e.step(-1)
        self.assertEqual(e.cuts.selected, 0)
        e.step(1)
        self.assertEqual(e.cuts.selected, 1)
        e.seek(35)
        self.assertIsNone(e.cuts.selected)
        self.assertFalse(e.inspector.isVisible())
        QTest.mouseClick(t, Qt.LeftButton, pos=QPoint(round(t.x(75)), 12))
        self.assertEqual(e.cuts.selected, 2)
        self.assertEqual(e.label.text(), "Segment 3")
        self.assertEqual(e.boundaries[0].text(), "00:00:02.000")
        QTest.keyClick(t, Qt.Key_R)
        self.assertEqual(e.canvas.tool, "Scale")
        t.select_audio(())
        e.seek(48)
        e.play()
        self.wait(lambda: e.cuts.selected == 2)
        e.player.pause()

    def test_shortcuts_segment_drag_and_crop(self):
        e, t = self.e, self.e.timeline
        t.setFocus()
        for frame, key in [(25, Qt.Key_I), (50, Qt.Key_O), (75, Qt.Key_I)]:
            e.seek(frame)
            QTest.keyClick(t, key)
        self.assertEqual(e.cuts.kept(), [(25, 50), (75, 100)])
        start = QPoint(round(t.x(37)), 50)
        end = QPoint(round(t.x(47)), 50)
        QTest.mousePress(t, Qt.LeftButton, pos=start)
        QTest.mouseMove(t, end)
        QTest.mouseRelease(t, Qt.LeftButton, pos=end)
        self.assertEqual(e.cuts.ranges[0], Segment(35, 60))
        self.assertEqual(t.playhead, 75)
        e.boundaries[0].setText("1.25")
        e.boundaries[0].editingFinished.emit()
        self.assertEqual(e.cuts.ranges[0].start, 31)
        e.seek(40)
        QTest.keyClick(t, Qt.Key_S)
        QTest.keyClick(t, Qt.Key_Delete)
        self.assertEqual(e.cuts.kept(), [(31, 40), (75, 100)])
        QTest.keyClick(t, Qt.Key_Equal)
        self.assertEqual(t.zoom, 2)
        e.crop_fields[2].setFocus()
        QTest.keyClick(e.crop_fields[2], Qt.Key_I)
        self.assertEqual(e.cuts.kept(), [(31, 40), (75, 100)])
        e.crop_fields[2].setText("160/2")
        QTest.keyClick(e.crop_fields[2], Qt.Key_Return)
        self.assertEqual(e.model.crop.w, 80)
        self.assertEqual(self.w.validate().size[0], 80)
        e.tool("Scale")
        before = e.canvas.crop_rect()
        origin = before.bottomRight().toPoint()
        dest = origin + QPoint(40, 25)
        QTest.mousePress(e.canvas, Qt.LeftButton, pos=origin)
        QTest.mouseMove(e.canvas, dest)
        QTest.mouseRelease(e.canvas, Qt.LeftButton, pos=dest)
        self.assertGreater(e.model.size[0], 80)
        self.assertEqual(e.canvas.crop_rect().topLeft(), before.topLeft())
        e.scale_fields[0].setText("40")
        e.scale_fields[0].editingFinished.emit()
        self.assertEqual(e.model.size[0], 40)

    def dialog(self, path=None):
        opened = []
        def select():
            dialog = self.app.activeModalWidget()
            opened.append(isinstance(dialog, QFileDialog) and not self.w.runner.busy)
            if path:
                name = dialog.findChild(QLineEdit, "fileNameEdit")
                name.selectAll()
                QTest.keyClicks(name, path.name)
                dialog.accept()
            else:
                dialog.reject()
        QTimer.singleShot(100, select)
        self.w.export()
        self.assertEqual(opened, [True])

    def test_save_chooser_and_real_export(self):
        self.dialog()
        self.assertIsNone(self.w.task)
        e = self.e
        for frame, mark in [(0, True), (25, False), (50, True), (75, False)]:
            e.seek(frame)
            e.mark(mark)
        e.model.crop = Crop(11, 13, 96, 80)
        e.resize_output(96, 64)
        self.w.settings.speed.setText("2")
        self.w.settings.target.setText(".12")
        e.toggle_mute()
        path = self.folder / "edited file.mp4"
        self.dialog(path)
        self.wait(lambda: not self.w.task)
        self.assertEqual(self.w.output_path, path, self.w.logs.toPlainText())
        video, audio = probe(path)
        self.assertEqual((video["codec_name"], video["width"], video["height"]), ("h264", 96, 64))
        self.assertEqual(video["sample_aspect_ratio"], "1:1")
        self.assertAlmostEqual(float(video["duration"]), 1, delta=.06)
        self.assertEqual(audio["codec_name"], "aac")
        self.assertAlmostEqual(float(audio["duration"]), 1, delta=.06)
        self.assertTrue(self.w.reveal.isVisible())
        # Compare decoded pixels with an independent select-based reference.
        def decode(file, filters):
            return subprocess.check_output([ffmpeg(), "-v", "error", "-i", file, "-an",
                                            *filters, "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
        expected = decode(self.source, ["-vf", "select='lt(t,1)+between(t,2,2.999)',"
                                       "setpts=N/(50*TB),crop=96:80:11:13:exact=1,scale=96:64,fps=25"])
        actual = decode(path, [])
        self.assertEqual(len(expected), len(actual))
        self.assertLess(sum(abs(x - y) for x, y in zip(expected, actual)) / len(actual), 12)

    def test_cancel_failure_and_source_protection(self):
        job = self.w.validate()
        args = command(job, self.source)
        self.w.render(self.source, args, job.duration)
        self.assertIn("original", self.w.status.text())
        path = self.folder / "existing.mp4"
        path.write_bytes(b"existing data")
        for options in [args, ["-invalid-option"]]:
            self.w.render(path, options, job.duration)
            if options is args:
                self.w.cancel.click()
            self.wait(lambda: not self.w.task)
            self.assertEqual(path.read_bytes(), b"existing data")
            self.assertFalse(list(self.folder.glob(".render-*")))

    def test_proxy_and_silent_playback(self):
        waveform = self.e.timeline.audio_rows[0].waveform
        self.assertIsNotNone(waveform)
        height = self.e.timeline.height()
        self.e.seek(25)
        self.e.mark(True)
        self.e.proxy.click()
        self.assertTrue(self.w.notification.isVisible())
        self.wait(lambda: self.w.task is None)
        self.assertFalse(self.w.notification.isVisible())
        self.wait(lambda: not self.e.loading)
        self.assertEqual(self.e.cuts.kept(), [(25, 100)])
        self.assertEqual(self.w.path, self.source)
        proxy = self.w.preview_path
        self.assertEqual(self.e.player.source().toLocalFile(), str(proxy))
        self.assertIs(self.e.timeline.audio_rows[0].waveform, waveform)
        self.e.proxy.click()
        self.wait(lambda: not self.e.loading)
        self.assertEqual(self.e.player.source().toLocalFile(), str(self.source))
        self.assertEqual(self.e.timeline.playhead, 25)
        self.assertFalse(self.w.notification.isVisible())
        self.e.proxy.click()
        self.wait(lambda: not self.e.loading)
        self.assertEqual(self.e.player.source().toLocalFile(), str(proxy))
        self.assertFalse(self.w.notification.isVisible())
        self.w.open_file(self.silent)
        self.wait(lambda: self.w.task is None and not self.e.loading)
        self.assertFalse(proxy.exists())
        self.assertFalse(self.w.settings.audio.isEnabled())
        self.assertFalse(self.e.timeline.audio_rows)
        self.assertEqual(self.e.timeline.selected_audio, ())
        self.assertLess(self.e.timeline.height(), height)
        self.assertFalse(self.e.cuts.ranges)
        self.e.seek(25)
        self.e.mark(True)
        self.e.seek(35)
        self.e.mark(False)
        self.e.seek(0)
        self.e.kept_only.setChecked(True)
        self.e.play()
        self.wait(lambda: self.e.timeline.playhead >= 26)
        self.wait(lambda: not self.e.player.isPlaying())
        self.assertLess(self.e.timeline.playhead, 40)

    def test_other_codecs_without_audio(self):
        self.w.settings.audio.setChecked(False)
        for i, codec in [(1, "hevc"), (2, "av1")]:
            self.w.settings.codec.setCurrentIndex(i)
            self.w.settings.preset.setCurrentIndex(self.w.settings.preset.count() - 1 if i == 2 else 0)
            self.e.seek(10)
            self.e.mark(True)
            self.e.seek(20)
            self.e.mark(False)
            job = self.w.validate()
            path = self.folder / f"{codec}.mp4"
            self.w.render(path, command(job, self.source), job.duration)
            self.wait(lambda: not self.w.task)
            self.assertEqual(self.w.output_path, path, self.w.logs.toPlainText())
            video, = probe(path)
            self.assertEqual(video["codec_name"], codec)
            self.assertEqual(int(video["nb_frames"]), 10)
