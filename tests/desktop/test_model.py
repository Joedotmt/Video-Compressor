import unittest
from itertools import product

from video_compressor.model import AudioTrack, Crop, Cuts, Geometry, Source, Segment, parse_time, timecode
from video_compressor.encoder import command, expression, metadata, plan, tempo


class MarkTests(unittest.TestCase):
    def setUp(self):
        self.cuts = Cuts(100)

    def marks(self, *points):
        for p in points:
            self.cuts.mark(abs(p), p > 0)

    def test_inferred_edges_and_independent_selection(self):
        self.marks(10, -20, -5, 30)
        self.assertEqual(self.cuts.kept(), [(0, 5), (10, 20), (30, 100)])
        self.cuts.selected = 0
        self.marks(40, -22)
        self.assertEqual(self.cuts.kept(), [(0, 5), (10, 22), (40, 100)])
        self.assertEqual(self.cuts.selected, 1)
        self.cuts.remove = True
        self.assertEqual(self.cuts.kept(), [(5, 10), (22, 40)])

    def test_adjacent_marks_replace_in_either_direction(self):
        self.marks(20, 30, 10, 10)
        self.assertEqual(self.cuts.kept(), [(10, 100)])
        self.marks(-40, -30, -38, -38)
        self.assertEqual(self.cuts.kept(), [(10, 38)])
        self.assertEqual(list(self.cuts.marks()), [(10, True), (38, False)])
        self.marks(-9, -6, 2)
        self.assertEqual(self.cuts.kept(), [(2, 6), (10, 38)])

    def test_explicit_and_inferred_edges(self):
        self.marks(-30)
        self.assertTrue(self.cuts.leading_out)
        self.cuts.move(0, 110)
        self.assertEqual(self.cuts.kept(), [(70, 100)])
        self.assertFalse(self.cuts.leading_out)
        self.cuts.move(0, -11)
        self.assertEqual(self.cuts.kept(), [(0, 30)])
        for frame, kind in [(0, False), (100, True)]:
            with self.assertRaises(ValueError):
                self.cuts.mark(frame, kind)

    def test_split_delete_touching_and_empty_remove(self):
        self.cuts.split(50)
        self.assertEqual(self.cuts.ranges, [Segment(0, 50), Segment(50, 100)])
        self.assertEqual(self.cuts.kept(), [(0, 100)])
        self.cuts.remove = True
        with self.assertRaises(ValueError):
            self.cuts.kept()
        self.cuts.delete()
        self.assertEqual(self.cuts.kept(), [(50, 100)])
        self.cuts.selected = 0
        self.cuts.delete()
        self.assertEqual(self.cuts.kept(), [(0, 100)])

    def test_mark_order_and_bounds(self):
        self.marks(40, -60, -20, 10, 80, -90)
        self.cuts.move(1, -100)
        self.assertEqual(self.cuts.ranges[1], Segment(20, 40))
        self.cuts.move(1, 200)
        self.assertEqual(self.cuts.ranges[1], Segment(60, 80))
        with self.assertRaises(ValueError):
            self.cuts.boundary(1, False, 90)
        self.cuts.boundary(1, True, 90, drag=True)
        self.assertEqual(self.cuts.ranges[1], Segment(79, 80))
        self.cuts.split(15)
        self.assertEqual(self.cuts.selected, 1)
        self.cuts.delete()
        self.assertEqual(self.cuts.kept(), [(10, 15), (79, 90)])


class GeometryTests(unittest.TestCase):
    def setUp(self):
        self.source = Source(1920, 1080, 30000 / 1001, 12.21, 10, (AudioTrack(0, 128),), "h264")
        self.geometry = Geometry(self.source)

    def test_snap_and_time(self):
        s = self.source
        self.assertEqual(s.index(s.duration), s.frames)
        self.assertEqual(s.seconds(s.frames), s.duration)
        for i in range(s.frames):
            self.assertEqual(s.index(s.seconds(i)), i)
        self.assertEqual(parse_time("01:02:03.456"), 3723.456)
        self.assertEqual(timecode(59.9999), "00:01:00.000")
        for text in ["1:60", "-1", "1:2:3:4", "1e5"]:
            with self.assertRaises(ValueError):
                parse_time(text)

    def test_all_handles_and_aspects(self):
        self.assertEqual(Crop.fit(self.source, 1), Crop(420, 0, 1080, 1080))
        c = Crop(100, 100, 640, 360)
        self.assertEqual(c.drag("move", -1000, 2000, self.source), Crop(0, 720, 640, 360))
        for edge, delta, ratio in product("nw n ne e se s sw w".split(), [-2000, -5, 0, 5, 2000], [0, 16/9, 1, 9/16]):
            crop = c.drag(edge, delta, delta, self.source, ratio)
            crop.validate(self.source)
            if ratio and min(crop.w, crop.h) > 4:
                self.assertLessEqual(abs(crop.w - crop.h * ratio), 2)
            self.geometry.drag_scale((640, 480), edge, delta, delta, bool(ratio))
            for n in self.geometry.size:
                self.assertTrue(2 <= n <= 16384 and n % 2 == 0)

    def test_stretch_is_independent_of_crop_rounding(self):
        self.geometry.resize(640, 2160)
        self.geometry.crop = Crop(1, 3, 321, 81)
        self.assertEqual(self.geometry.size, (106, 162))
        self.geometry.crop = Crop(1, 3, 324, 81)
        self.assertEqual(self.geometry.size, (108, 162))

    def test_arithmetic_and_probe(self):
        self.assertEqual(expression(" (1920 / 2) - 10 * -2 "), 980)
        for text in ["1/0", "func(1)", "2**3", "1;2", "()", "1e3", "1.2.3", "2(3)", "1//2"]:
            with self.assertRaises(ValueError):
                expression(text)
        video = dict(codec_type="video", width=1920, height=1080, avg_frame_rate="0/0",
                     r_frame_rate="30000/1001", side_data_list=[dict(rotation=-90)])
        data = {"format": {"duration": "2"}, "streams": [video, {"codec_type": "audio"}]}
        s = metadata(data, 1048576)
        self.assertEqual((s.width, s.height, s.audio_tracks[0].kbps, s.fps), (1080, 1920, 128, 30000 / 1001))

    def test_budget_and_native_threads(self):
        c = Cuts(self.source.frames)
        c.mark(30, True)
        c.mark(90, False)
        job = plan(self.geometry, c, target="10", fps="30000/1001", speed="2",
                   codec="libx264", preset="fast", tune="", audio_kbps="128")
        self.assertAlmostEqual(job.duration, 1.001)
        self.assertEqual(job.video_bps, int((10 * 8388608 / job.duration - 128000) * .97))
        args = command(job, "sample.mp4")
        self.assertIn("-ss", args)
        self.assertNotIn("-threads", args)
        self.assertIn("fps=30000/1001", job.filters)
        self.assertEqual(tempo(.125), "atempo=0.5,atempo=0.5,atempo=0.5")
        self.assertEqual(tempo(10000), "atempo=100,atempo=100")

    def test_audio_stream_order_and_budget(self):
        data = {"format": {"duration": "10"}, "streams": [
            dict(codec_type="video", width=1280, height=720, avg_frame_rate="30/1"),
            dict(codec_type="audio", bit_rate="192000", tags={"handler_name": "SoundHandler"}),
            dict(codec_type="subtitle"),
            dict(codec_type="audio", tags={"language": "eng", "BPS": "64000"}),
            dict(codec_type="audio", tags={"title": "Microphone"}),
        ]}
        source = metadata(data, 10 * 1048576)
        self.assertEqual(source.audio_tracks, (AudioTrack(0, 192), AudioTrack(1, 64, language="eng"),
                                               AudioTrack(2, 128, "Microphone")))

        def estimate(target):
            return plan(Geometry(source), Cuts(source.frames), target=target, fps="30", speed="1",
                        codec="libx264", preset="fast", tune="", audio_kbps="96", audio_indices=(2, 0))

        auto = estimate(None)
        self.assertEqual([track.index for track in auto.audio_tracks], [0, 2])
        self.assertEqual(auto.audio_bps, 192000)
        self.assertEqual(auto.video_bps, int((8388608 - 384000) * .97))
        self.assertEqual(estimate("10").video_bps, int((8388608 - 192000) * .97))

    def test_auto_size_tracks_output_pixels_frames_and_duration(self):
        cuts = Cuts(self.source.frames)

        def estimate(fps="30000/1001", speed="1", audio="128"):
            return plan(self.geometry, cuts, target=None, fps=fps, speed=speed,
                        codec="libx264", preset="fast", tune="", audio_kbps=audio)

        original = estimate()
        self.assertAlmostEqual(original.target_mb, self.source.size_mb, places=5)
        self.geometry.resize(960, 540)
        half = estimate()
        self.assertAlmostEqual(half.video_bps, original.video_bps / 4, delta=1)
        self.assertEqual(half.audio_bps, original.audio_bps)
        self.assertLess(half.target_mb, original.target_mb)
        silent = estimate(audio=None)
        self.assertEqual(silent.video_bps, half.video_bps)
        self.assertAlmostEqual(half.target_mb - silent.target_mb, half.audio_bps * half.duration / 8388608)
        self.geometry.resize(1920, 1080)
        self.geometry.crop = Crop(100, 100, 960, 540)
        self.assertEqual(estimate().video_bps, half.video_bps)
        self.assertAlmostEqual(estimate(fps="15000/1001").video_bps, half.video_bps / 2, delta=1)
        self.assertAlmostEqual(estimate(speed="2").target_mb, half.target_mb / 2)
        cuts.mark(120, False)
        trimmed = estimate()
        self.assertEqual(trimmed.video_bps, half.video_bps)
        self.assertAlmostEqual(trimmed.target_mb, half.target_mb * trimmed.duration / half.duration)
