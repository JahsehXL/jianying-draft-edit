"""End-to-end tests for scripts/jy.py with isolated generated fixtures."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from PIL import Image

import jy


class JyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.media = self.root / "media"
        self.media.mkdir()
        (self.root / "output").mkdir()
        Image.new("RGB", (240, 135), "#2366a2").save(self.media / "demo.png")
        self.job = dict(
            action="create",
            root="media",
            out="output/base.json",
            spec=dict(
                width=1280,
                height=720,
                fps=30,
                clips=[dict(op="add_image", path="demo.png", duration=1)],
            ),
        )

    def cli(self, job, ok=True):
        result = subprocess.run(
            [sys.executable, jy.__file__, "-"],
            cwd=self.root,
            input=json.dumps(job).encode(),
            capture_output=True,
            timeout=45,
        )
        self.assertEqual(result.returncode, 0 if ok else 1, result.stdout or result.stderr)
        reply = json.loads(result.stdout)
        self.assertEqual(reply["ok"], ok)
        return reply.get("result") if ok else reply["error"]

    def test_edit_and_snapshot_guards(self):
        base = self.cli(self.job)
        self.cli(self.job, False)
        self.assertEqual(base["canvas"], {"width": 1280, "height": 720, "fps": 30})
        self.assertEqual(base["segments"][0]["clip"]["scale"], 1)
        new = "output/new.json"
        op = dict(op="transform", id=base["segments"][0]["id"], scale=1.1)
        job = dict(action="edit", input=self.job["out"], sha256=base["sha256"], operations=[op])
        self.assertTrue(self.cli(dict(job, dry_run=True))["changes"]["count"])
        self.cli(dict(job, out=new, sha256="stale"), False)
        self.cli(dict(job, out=new, operations=[op, dict(op="typo")]), False)
        self.assertFalse((self.root / new).exists())
        self.cli(dict(job, out=new))
        self.assertEqual(self.cli(dict(action="describe", input=job["input"]))["sha256"], base["sha256"])
        self.assertTrue(self.cli(dict(action="check", input=new, against=job["input"]))["changes"]["count"])
        self.cli(dict(job, out="missing_dir/new.json"), False)

    def test_batch_error_index_and_review_validation(self):
        base = self.cli(self.job)
        err0 = self.cli(
            dict(
                action="edit",
                input=self.job["out"],
                root="media",
                dry_run=True,
                operations=[
                    dict(op="transform", id="MISSING", scale=1.2),
                    dict(op="add_image", path="demo.png"),
                ],
            ),
            False,
        )
        self.assertIn("operations[0]", err0["message"])
        err1 = self.cli(
            dict(
                action="edit",
                input=self.job["out"],
                root="media",
                dry_run=True,
                operations=[
                    dict(op="add_image", path="demo.png"),
                    dict(op="transform", id="MISSING", scale=1.2),
                ],
            ),
            False,
        )
        self.assertIn("operations[1]", err1["message"])
        self.cli(
            dict(action="review", input=self.job["out"], root="media",
                 out="output/bad_fps", fps=True, no_ocr=True),
            False,
        )
        self.cli(
            dict(action="review", input=self.job["out"], root="media",
                 out="output/bad_start", start=False, no_ocr=True),
            False,
        )
        self.assertTrue(base["segments"])

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg needed for end-to-end workflow")
    def test_create_edit_review_build_end_to_end(self):
        video = self.media / "source.mp4"
        subprocess.run(
            [
                "ffmpeg", "-nostdin", "-v", "error",
                "-f", "lavfi", "-i", "testsrc=duration=4:size=320x180:rate=30",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                str(video),
            ],
            check=True,
            timeout=30,
        )
        created = self.cli(
            dict(
                action="create",
                root="media",
                out="output/video.json",
                spec=dict(
                    width=1920,
                    height=1080,
                    fps=30,
                    clips=[dict(op="add_video", path="source.mp4", duration=3)],
                ),
                operations=[
                    dict(op="add_text", text="第一次剪辑", start=0.2, duration=2, size=10)
                ],
            )
        )
        self.assertEqual(created["canvas"], {"width": 1920, "height": 1080, "fps": 30})
        described = self.cli(dict(action="describe", input="output/video.json"))
        vid_id = next(s["id"] for s in described["segments"] if s["type"] == "video")
        zoomed = self.cli(
            dict(
                action="edit",
                input="output/video.json",
                sha256=described["sha256"],
                dry_run=True,
                operations=[dict(op="zoom", id=vid_id, points=[[0, 1], [0.25, 1.08], [0.7, 1]])],
            )
        )
        self.assertTrue(zoomed["changes"]["count"])
        reviewed = self.cli(
            dict(
                action="review",
                root="media",
                input="output/video.json",
                out="output/review",
                no_ocr=True,
            )
        )
        self.assertEqual(reviewed["mode"], "standard")
        self.assertIn("overview", reviewed["boards"]["before"])
        self.assertIn("frames", reviewed["video"])
        self.assertTrue((self.root / "output/review/before/preview.mp4").is_file())
        built = self.cli(
            dict(action="build", root="media", input="output/video.json", out="output/FirstDraft")
        )
        self.assertTrue((Path(built["path"]) / "draft_content.json").is_file())


if __name__ == "__main__":
    unittest.main()
