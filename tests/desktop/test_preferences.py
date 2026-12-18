"""Portable checks for the text format and hardware encoder selection."""
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from subprocess import CompletedProcess

from video_compressor.devices import Device, probe_device
from video_compressor.encoder import command, plan
from video_compressor.model import AudioTrack, Cuts, Geometry, Source
from video_compressor.shortcuts import ACTIONS, DEFAULT_TEXT, Bindings, read_shortcuts


class ShortcutTests(unittest.TestCase):
    def test_round_trip_defaults_aliases_and_disabled(self):
        bindings = Bindings(DEFAULT_TEXT)
        self.assertEqual(list(bindings.keys), list(ACTIONS))
        self.assertEqual(bindings.actions, Bindings().actions)
        bindings = Bindings("# note\nmark_in = Ctrl+K | J\nmark_out =\n")
        self.assertEqual([k.toString() for k in bindings.keys["mark_in"]], ["Ctrl+K", "J"])
        self.assertFalse(bindings.keys["mark_out"])
        self.assertEqual([k.toString() for k in bindings.keys["zoom_in"]], ["+", "="])

    def test_invalid_assignments(self):
        for text in ("mark_in = Shift+InvalidKey", "mark_in = Ctrl+K, Ctrl+G", "other = A",
                     "mark_in = J\nmark_in = K", "mark_in = ctrl+o", "mark_in = | K", "bad line"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                Bindings(text)

    def test_only_unchanged_previous_defaults_are_migrated(self):
        previous = {"mark_in": "I", "mark_out": "O", "split": "B", "scale": "S"}
        old = DEFAULT_TEXT
        for key, value in previous.items():
            old = old.replace(f"{key} = {ACTIONS[key][1]}\n", f"{key} = {value}\n")
        with TemporaryDirectory() as folder:
            path = Path(folder) / "shortcuts.txt"
            path.write_text(old)
            self.assertEqual(read_shortcuts(path), DEFAULT_TEXT)
            self.assertEqual(path.read_text(), DEFAULT_TEXT)
            custom = old.replace("mark_in = I", "mark_in = K")
            path.write_text(custom)
            self.assertEqual(read_shortcuts(path), custom)
            self.assertEqual(path.read_text(), custom)


class GPUCommands(unittest.TestCase):
    def setUp(self):
        source = Source(1920, 1080, 30, 10, 12, (AudioTrack(0, 128),), "h264")
        cuts = Cuts(source.frames)
        for frame, mark in ((10, True), (20, False), (50, True), (60, False)):
            cuts.mark(frame, mark)
        self.job = plan(Geometry(source), cuts, target="1", fps="30", speed="1",
                        codec="libx265", preset="fast", tune="grain", audio_kbps="128")

    def test_upload_after_concat_and_software_options(self):
        card = Device("slot2", "Test GPU", "vaapi", "/dev/dri/renderD129", ("libx265",))
        gpu = command(self.job, "input.mp4", card)
        self.assertEqual(gpu[:2], ["-vaapi_device", card.selector])
        graph = gpu[gpu.index("-filter_complex") + 1]
        self.assertIn("concat=n=2:v=1:a=1", graph)
        self.assertIn("fps=30,format=nv12,hwupload[outv]", graph)
        self.assertIn("hevc_vaapi", gpu)
        self.assertIn("hvc1", gpu)
        cpu = command(self.job, "input.mp4")
        for flag in ("-tune", "-preset", "-pix_fmt"):
            self.assertNotIn(flag, gpu)
            self.assertIn(flag, cpu)
        self.assertIn("libx265", cpu)
        self.assertNotIn("hwupload", " ".join(cpu))

    def test_short_clip_buffer_only_for_tested_encoders(self):
        gpu = Device("slot2", "Test GPU", "vaapi", "/dev/dri/renderD129", ("libx264", "libx265"))
        job = replace(self.job, codec="libx264", duration=1, ranges=[(0, 1)], video_bps=2_000_000)
        args = command(job, "sample.mp4", gpu)
        self.assertEqual(args[args.index("-maxrate:v") + 1], "2100000")
        self.assertEqual(args[args.index("-bufsize:v") + 1], "500000")
        self.assertNotIn("-bufsize:v", command(replace(job, codec="libx265"), "sample.mp4", gpu))
        self.assertNotIn("-bufsize:v", command(replace(job, duration=15), "sample.mp4", gpu))
        self.assertNotIn("-bufsize:v", command(replace(job, video_bps=8000), "sample.mp4"))

    def test_probe_only_accepts_working_encoders_and_targets_cuda_uuid(self):
        card = Device("GPU-123", "Test GPU", "nvenc", "GPU-123")
        outcomes = [CompletedProcess([], code) for code in (0, 1, 0)]
        with patch("video_compressor.devices._run", side_effect=outcomes) as run:
            result = probe_device("ffmpeg", card)
        self.assertEqual(result.codecs, ("libx264", "libaom-av1"))
        for call in run.call_args_list:
            args, env = call.args
            self.assertEqual(env["CUDA_VISIBLE_DEVICES"], card.selector)
            self.assertEqual(args[args.index("-gpu") + 1], "0")
        with self.assertRaises(ValueError):
            command(self.job, "input.mp4", result)
