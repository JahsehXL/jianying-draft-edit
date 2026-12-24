import copy
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from PIL import Image

import assemble
import draft


class AssembleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        Image.new("RGB", (64, 48), "#026280").save(self.root / "still.png")
        self.clip = {"op": "add_image", "path": "still.png"}

    def timeline(self, *clips):
        return assemble.create({"width": 640, "height": 480, "fps": 30, "clips": list(clips)},
                               self.root)

    def test_image_append_and_overlay(self):
        doc = self.timeline(dict(self.clip, transition="叠化", duration=1), self.clip,
                            dict(self.clip, track="Overlay", start=.5))
        self.assertEqual(doc["duration"], 4_000_000)
        self.assertEqual([t["name"] for t in doc["tracks"]], ["Video", "Overlay"])
        top, overlay = [t["segments"] for t in doc["tracks"]]
        self.assertEqual([s["target_timerange"]["start"] for s in top], [0, 1_000_000])
        self.assertEqual([s["track_render_index"] for s in top], [0, 0])
        self.assertGreater(overlay[0]["render_index"], top[0]["render_index"])
        self.assertIn(doc["materials"]["transitions"][0]["id"], top[0]["extra_material_refs"])
        draft.check(doc)

    def test_insert_preserves_existing_data(self):
        doc = self.timeline(self.clip)
        doc["private_extension"] = {"test": [1, 2]}
        older = copy.deepcopy(doc)
        result = assemble.insert(doc, self.clip, self.root)
        self.assertEqual(doc, older)
        self.assertEqual(result["private_extension"], older["private_extension"])
        self.assertEqual(result["tracks"][0]["segments"][0], older["tracks"][0]["segments"][0])
        self.assertEqual(result["duration"], 6_000_000)

    def test_default_placement_appends_to_native_video_track(self):
        doc = self.timeline(self.clip)
        doc["tracks"][0].update(type="mixed", name="")
        result = assemble.insert(doc, self.clip, self.root)
        self.assertEqual(len(result["tracks"]), 1)
        self.assertEqual(result["tracks"][0]["segments"][1]["target_timerange"]["start"], 3_000_000)

    def test_reject_bad_inputs(self):
        doc = self.timeline(self.clip)
        for changes in (dict(start=1), dict(start=False), dict(duration=float("nan")),
                        dict(duration=0), {"in": .1}, dict(volume=1), dict(duartion=1),
                        dict(path="missing.png"), dict(path="../still.png"),
                        dict(path="C:still.png"), dict(path="a:still.png"),
                        dict(path="https://example.org/still.png"),
                        dict(transition="undefined"), dict(transition_duration=.1)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                assemble.insert(doc, dict(self.clip, **changes), self.root)

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg needed for silent test video")
    def test_video_trim_speed_and_build(self):
        video = self.root / "plate.mp4"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                        "color=c=green:size=64x48:rate=30:duration=2", "-an",
                        "-c:v", "mpeg4", str(video)], check=True, timeout=20)
        clip = {"op": "add_video", "path": video.name, "in": .25, "duration": .5, "speed": 2, "volume": 0}
        doc = self.timeline(clip)
        segment = doc["tracks"][0]["segments"][0]
        self.assertEqual(segment["source_timerange"], {"start": 250_000, "duration": 1_000_000})
        self.assertEqual(segment["target_timerange"], {"start": 0, "duration": 500_000})
        self.assertEqual(segment["speed"], 2)
        self.assertEqual(segment["volume"], 0)
        with tempfile.TemporaryDirectory() as library:
            dest = Path(library) / "Draft"
            draft.build(doc, self.root, dest)
            self.assertEqual(draft.read(dest / "draft_content.json")["tracks"], doc["tracks"])
