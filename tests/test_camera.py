import unittest

import cv2
import numpy as np

import camera


class TestCamera(unittest.TestCase):
    def setUp(self):
        self.img = np.zeros((180, 320), dtype=np.uint8)
        rng = np.random.default_rng(20)
        self.img[40:130, 80:180] = rng.integers(0, 220, (90, 100), dtype=np.uint8)
        self.box = (.25, .25, .30, .45)

    def test_translation_and_cut(self):
        frames = [(i/12, np.roll(self.img, 3*i, axis=1)) for i in range(6)]
        frames.append((.5, np.full_like(self.img, 245)))
        track, status = camera.track(frames, self.box)
        self.assertEqual(status, "shot_change")
        self.assertEqual(len(track), 6)
        self.assertAlmostEqual(track[-1]["x"]-track[0]["x"], 15/320, places=3)

    def test_empty_region(self):
        track, status = camera.track([(0, np.zeros_like(self.img))], self.box)
        self.assertFalse(track)
        self.assertEqual(status, "insufficient_features")

    def test_only_spaced_peaks_inside_window(self):
        peaks = [dict(time=t, score=v) for t, v in
                 [(0, 1), (.4, .7), (.6, .8), (1.8, .5), (2.1, .9), (2.9, .9)]]
        self.assertEqual([p["time"] for p in camera.choose(peaks, 0, 3)], [.6, 2.1])

    def test_source_timing_and_safe_framing(self):
        s = dict(id="s", material_id="m", clip=dict(scale=dict(x=1, y=1), transform=dict(x=0, y=0)),
                 target_timerange=dict(start=3000000, duration=2000000),
                 source_timerange=dict(start=18000000, duration=2000000))
        mat = dict(id="m", width=1080, height=1080, type="video", path="example.mp4")
        doc = dict(duration=5000000, materials=dict(videos=[mat]), tracks=[dict(segments=[s])])
        camera.select(doc, "s")
        def propose(x):
            return camera.motion(s, mat, mat, [dict(time=4, x=x, y=.5)],
                                 [dict(time=4, score=.9)], self.box, .12)
        self.assertFalse(propose(.95))
        keys = propose(.6)
        self.assertEqual(len(keys), 6)
        for _, scale, x, y in keys:
            self.assertLessEqual(abs(x), scale-1)
            self.assertLessEqual(abs(y), scale-1)
        self.assertEqual(keys[0][1:], [1, 0, 0])
        self.assertEqual(keys[-1][1:], [1, 0, 0])
        self.assertLess(keys[2][2], 0)
        try:
            import pyJianYingDraft
        except ImportError:
            self.skipTest("Install pyJianYingDraft for camera application")
        camera.apply(doc, s, keys)
        for curve in s["common_keyframes"]:
            self.assertEqual(curve["keyframe_list"][2]["time_offset"], 19000000)
        with self.assertRaises(ValueError):
            camera.select(doc, "s")
