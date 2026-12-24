"""End-to-end CLI and optional MCP tests with an isolated image fixture."""
import asyncio
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from PIL import Image

import agent_server
import jy


class AgentTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.media = self.root/"media"
        self.media.mkdir()
        (self.root/"output").mkdir()
        Image.new("RGB", (240, 135), "#2366a2").save(self.media/"demo.png")
        self.job = dict(action="create", root="media", out="output/base.json",
                        spec=dict(width=1280, height=720, fps=30,
                                  clips=[dict(op="add_image", path="demo.png", duration=1)]))

    def cli(self, job, ok=True):
        result = subprocess.run([sys.executable, jy.__file__, "-"], cwd=self.root,
                                input=json.dumps(job).encode(), capture_output=True, timeout=45)
        self.assertEqual(result.returncode, 0 if ok else 1, result.stdout or result.stderr)
        reply = json.loads(result.stdout)
        self.assertEqual(reply["ok"], ok)
        return reply.get("result") if ok else reply["error"]

    def test_edit(self):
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
        self.assertFalse((self.root/new).exists())
        self.cli(dict(job, out=new))
        self.assertEqual(self.cli(dict(action="describe", input=job["input"]))["sha256"], base["sha256"])
        self.assertTrue(self.cli(dict(action="check", input=new, against=job["input"]))["changes"]["count"])
        self.cli(dict(job, out="missing_dir/new.json"), False)

    def test_batch_error_index_and_review_validation(self):
        base = self.cli(self.job)
        err0 = self.cli(dict(action="edit", input=self.job["out"], root="media", dry_run=True,
                             operations=[dict(op="transform", id="MISSING", scale=1.2),
                                         dict(op="add_image", path="demo.png")]), False)
        self.assertIn("operations[0]", err0["message"])
        err1 = self.cli(dict(action="edit", input=self.job["out"], root="media", dry_run=True,
                             operations=[dict(op="add_image", path="demo.png"),
                                         dict(op="transform", id="MISSING", scale=1.2)]), False)
        self.assertIn("operations[1]", err1["message"])
        self.cli(dict(action="review", input=self.job["out"], root="media",
                      out="output/bad_fps", fps=True, no_ocr=True), False)
        self.cli(dict(action="review", input=self.job["out"], root="media",
                      out="output/bad_start", start=False, no_ocr=True), False)
        self.assertTrue(base["segments"])

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg needed for examples workflow")
    def test_examples_end_to_end(self):
        examples = Path(jy.__file__).resolve().parent.parent / "examples"
        video = self.media / "source.mp4"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error",
                        "-f", "lavfi", "-i", "testsrc=duration=4:size=320x180:rate=30",
                        "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(video)],
                       check=True, timeout=30)
        created = self.cli(json.loads((examples / "create.json").read_text(encoding="utf-8")))
        self.assertEqual(created["canvas"], {"width": 1920, "height": 1080, "fps": 30})
        described = self.cli(json.loads((examples / "describe.json").read_text(encoding="utf-8")))
        vid_id = next(s["id"] for s in described["segments"] if s["type"] == "video")
        edit_req = json.loads((examples / "edit.json").read_text(encoding="utf-8"))
        edit_req["operations"][0]["id"] = vid_id
        self.assertTrue(self.cli(edit_req)["changes"]["count"])
        review_req = json.loads((examples / "review.json").read_text(encoding="utf-8"))
        review_req["no_ocr"] = True
        reviewed = self.cli(review_req)
        self.assertIn("overview", reviewed["boards"]["before"])
        self.assertIn("frames", reviewed["video"])
        built = self.cli(json.loads((examples / "build.json").read_text(encoding="utf-8")))
        self.assertTrue((Path(built["path"]) / "draft_content.json").is_file())

    def test_scope(self):
        for path in ("../outside", "https://example.org", "//host/share", "C:relative.json",
                     str(self.root.parent)):
            with self.assertRaises(ValueError):
                agent_server.scoped(self.root, path)
        with self.assertRaises(ValueError):
            agent_server.guard(self.root, "not-a-dict")
        with self.assertRaises(ValueError):
            agent_server.guard(self.root, dict(action="build", root="media", out="output/x"))
        with self.assertRaises(ValueError):
            agent_server.guard(self.root, dict(self.job, out="media/new.json"))
        with self.assertRaises(ValueError):
            agent_server.guard(self.root, dict(self.job, operations=[{"path": "../outside"}]))
        with self.assertRaises(ValueError):
            agent_server.guard(self.root, dict(self.job, operations=[{"path": str(self.root.parent/"file")}]))
        self.assertFalse(agent_server.call(self.root, dict(action="shell"))["ok"])

    @unittest.skipUnless(importlib.util.find_spec("mcp"), "Optional MCP SDK")
    def test_stdio(self):
        asyncio.run(self.session())

    async def session(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        params = StdioServerParameters(command=sys.executable,
                                       args=[agent_server.__file__, "--workspace", str(self.root)])
        async with stdio_client(params) as (rx, tx), ClientSession(rx, tx) as client:
            await client.initialize()
            names = {t.name for t in (await client.list_tools()).tools}
            self.assertEqual(names, {"jy_capabilities", "jy_request", "jy_preview"})
            caps = await client.call_tool("jy_capabilities", {})
            self.assertIsNotNone(caps.structuredContent, caps.content)
            self.assertIn("add_text", caps.structuredContent["result"]["operations"])

            async def run(req):
                reply = await client.call_tool("jy_request", {"request": req})
                data = reply.structuredContent
                self.assertTrue(data["ok"], data)
                return data["result"]

            base = await run(self.job)
            seg = base["segments"][0]["id"]
            new = "output/new.json"
            await run(dict(action="edit", input=self.job["out"], out=new,
                           operations=[dict(op="transform", id=seg, scale=1.1)]))
            report = await run(dict(action="review", input=new, root="media",
                                    out="output/review", no_ocr=True))
            self.assertEqual(report["mode"], "standard")
            self.assertIn("overview", report["boards"]["before"])
            self.assertTrue((self.root/"output/review/before/preview.mp4").is_file())
            preview = await client.call_tool("jy_preview", {"review": "output/review"})
            self.assertEqual(preview.content[0].type, "image")
            missing = await client.call_tool("jy_preview", {"review": "output/review", "stage": "after"})
            self.assertTrue(missing.isError)
            saved = await run(dict(action="build", input=new, root="media", out="output/proof"))
            self.assertTrue((Path(saved["path"])/"draft_content.json").is_file())
