from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
import draft
import jy
import native_ops
import review_video
import transaction
from test_edits import sample


class NativeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.doc = sample()
        self.doc["id"] = "primary"
        self.seg = self.doc["tracks"][0]["segments"][0]

    def test_nested_transform_and_guard(self):
        self.seg["source_timerange"]["start"] = 0
        self.doc["materials"]["drafts"] = [dict(id="ref", draft=sample())]
        self.seg["extra_material_refs"] = ["ref"]
        op = dict(op="focus", id="a", points=[[0,1,0,0],[.5,1.4,.1,-.2]])
        result = native_ops.apply(self.doc, op, self.root)
        keys = result["tracks"][0]["segments"][0]["common_keyframes"]
        self.assertEqual(keys[0]["property_type"], "KFTypeScaleX")
        self.assertEqual(len(keys[0]["keyframe_list"]), 16)
        row = next(r for r in review_video.flatten(result, set()) if r["parents"] and r["kind"] == "video")
        self.assertEqual(review_video.transform(row, .7), (1.4,1.4,.1,-.2))
        self.assertLess(review_video.transform(row, .1)[0], 1.08)
        with self.assertRaisesRegex(ValueError, "uncover"):
            native_ops.apply(self.doc, dict(op, points=[[0,1,0,0],[.5,1.1,.5,0]]), self.root)
        keys[0]["property_type"] = "UNIFORM_SCALE"
        with self.assertRaisesRegex(ValueError, "KFTypeScaleX"):
            draft.check(result)

    def test_rectangle_template(self):
        mask = dict(id="ref", constant_material_id="orig", resource_type="rectangle", type="mask",
                    resource_id="preset", path=str(self.root), config={})
        template = self.root / "template.json"
        draft.write(template, dict(materials=dict(common_mask=[mask])))
        op = dict(op="rectangle", id="a", template=str(template),
                  points=[[0,0,0,.4,.2,0,.1],[.8,.5,0,.5,.2,10,.2]])
        out = native_ops.apply(self.doc, op, self.root)
        native = out["materials"]["common_mask"][0]
        self.assertNotEqual(native["constant_material_id"], "orig")
        seg = out["tracks"][0]["segments"][0]
        self.assertIn(native["id"], seg["extra_material_refs"])
        keys = seg["common_keyframes"]
        self.assertEqual({k["material_id"] for k in keys}, {native["constant_material_id"]})
        self.assertEqual(keys[2]["property_type"], "KFTypeCommonMaskSizeWidth")
        self.assertEqual(keys[0]["keyframe_list"][0]["time_offset"], 2000000)
        self.assertEqual(len(keys), 6)
        with self.assertRaises(ValueError):
            native_ops.apply(out, op, self.root)

    def test_image_replacement_shared(self):
        self.doc["materials"]["videos"][0].update(type="photo", path="old.png")
        Image.new("RGB", (128, 96), "red").save(self.root/"new.png")
        op = dict(op="replace_media", id="a", old="old.png", path="new.png")
        result = native_ops.apply(self.doc, op, self.root)
        a,b = result["tracks"][0]["segments"]
        self.assertNotEqual(a["material_id"], b["material_id"])
        self.assertEqual(a["target_timerange"], self.seg["target_timerange"])
        self.assertEqual(result["materials"]["videos"][0]["path"], "old.png")
        with self.assertRaises(ValueError):
            native_ops.apply(self.doc, dict(op, old="stale"), self.root)

    def test_resource_query(self):
        row = jy.execute(dict(action="resources", kind="transition", query="叠化", limit=1))
        self.assertIn("叠化", row["items"][0]["key"])

    def test_full_cli_roundtrip(self):
        root, job = self.root/"工程", self.root/"任务"
        root.mkdir()
        main = root/transaction.MAIN
        draft.write(main, self.doc)
        before = main.read_bytes()
        mapping = root/"common_attachment"/"attachment_id_mapping.json"
        mapping.parent.mkdir()
        draft.write(mapping, dict(id_mapping=dict(next_index="8", mapping=[])))
        base = dict(root=str(root), job=str(job))
        source = jy.execute(dict(base, action="prepare"))["base"]
        out = str(job/"edited.json")
        op = dict(op="insert_subtitle", id="c", old="Hi", text="字幕", start=1, duration=.5)
        jy.execute(dict(action="edit", input=source, operations=[op], out=out))
        stage = jy.execute(dict(base, action="stage", input=out))
        self.assertEqual(stage["captions"][0]["new"]["text"], "字幕")
        token = stage["token"]
        write = transaction._write_manifest
        def fail_after_update(job, info):
            if info["state"] == "applied":
                raise OSError("failure")
            write(job, info)
        with patch.object(transaction, "_write_manifest", side_effect=fail_after_update):
            with self.assertRaises(OSError):
                jy.execute(dict(base, action="apply", token=token))
        self.assertEqual(main.read_bytes(), before)
        jy.execute(dict(base, action="apply", token=token))
        added = draft.read(main)["tracks"][1]["segments"][-1]
        self.assertEqual(draft.read(mapping)["id_mapping"]["mapping"], [dict(short_id="8",uuid=added["id"])])
        jy.execute(dict(base, action="restore", token=token))
        self.assertEqual(main.read_bytes(), before)
        self.assertEqual(draft.read(mapping)["id_mapping"]["mapping"], [])
