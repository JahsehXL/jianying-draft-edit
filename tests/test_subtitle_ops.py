import copy
import json
import tempfile
import unittest
from pathlib import Path

import edits
from test_edits import sample


class SubtitleOperationsTests(unittest.TestCase):
    def test_highlight_splits_utf16_ranges_without_changing_shared_material(self):
        doc = sample()
        mat = doc["materials"]["texts"][0]
        style = {"range": [0, 6], "size": 9, "strokes": [{"width": .2}],
                 "fill": {"content": {"render_type": "solid", "solid": {"color": [1, 1, 1]}}}}
        mat["content"] = json.dumps({"text": "😀猫猫爱猫", "styles": [style]}, ensure_ascii=False)
        out = edits.apply(doc, [dict(op="highlight", id="c", old="😀猫猫爱猫", keyword="猫", color="#FF0080")])
        c, d = out["tracks"][1]["segments"]
        self.assertEqual(d["material_id"], "t")
        self.assertNotEqual(c["material_id"], "t")
        styles = json.loads(out["materials"]["texts"][-1]["content"])["styles"]
        self.assertEqual([x["range"] for x in styles], [[0, 2], [2, 3], [3, 4], [4, 5], [5, 6]])
        self.assertEqual(styles[1]["fill"]["content"]["solid"]["color"], [1, 0, 128/255])
        self.assertEqual(styles[-1]["strokes"], style["strokes"])
        self.assertEqual(json.loads(mat["content"])["styles"], [style])

    def test_highlight_rejects_unknown_style_wrong_text_and_missing_keyword(self):
        doc = sample()
        cases = [dict(old="Hi", keyword="x", color="#FF0000"),
                 dict(old="wrong", keyword="H", color="#FF0000"),
                 dict(old="Hi", keyword="H", color="red")]
        for fields in cases:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                edits.apply(doc, [dict(op="highlight", id="c", **fields)])
        doc["materials"]["texts"][0]["content"] = json.dumps({"text": "Hi", "styles": [
            {"range": [0, 2], "fill": {"content": {"render_type": "gradient"}}}]})
        with self.assertRaisesRegex(ValueError, "solid"):
            edits.apply(doc, [dict(op="highlight", id="c", old="Hi", keyword="Hi", color="#ff0000")])

    def test_insert_preserves_shared_style_and_does_not_share_animation_slot(self):
        doc = sample()
        doc["materials"]["material_animations"] = [dict(id="an", type="sticker_animation", animations=[])]
        doc["tracks"][1]["segments"][0]["extra_material_refs"] = ["an"]
        before = copy.deepcopy(doc)
        out = edits.apply(doc, [dict(op="insert_subtitle", id="c", old="Hi", text="你好", start=1, duration=.5)])
        original, other, added = out["tracks"][1]["segments"]
        self.assertNotEqual(original["id"], added["id"])
        self.assertNotEqual(original["material_id"], added["material_id"])
        self.assertNotEqual(original["extra_material_refs"], added["extra_material_refs"])
        self.assertEqual(json.loads(out["materials"]["texts"][-1]["content"])["text"], "你好")
        self.assertEqual(doc, before)

    def test_matching_collisions_and_animation_are_rejected(self):
        doc = sample()
        for op in [dict(op="replace_text", id="c", old="wrong", text="x"),
                   dict(op="insert_subtitle", id="c", old="Hi", text="x", start=.7, duration=.5)]:
            with self.assertRaises(ValueError):
                edits.apply(doc, [op])
        doc["tracks"][1]["segments"][0]["common_keyframes"] = [dict(property_type="KFTypePositionX")]
        with self.assertRaises(ValueError):
            edits.apply(doc, [dict(op="insert_subtitle", id="c", old="Hi", text="x", start=1, duration=.5)])

    def test_alternative_content_and_shared_metadata_are_preserved(self):
        doc = sample()
        doc["materials"]["texts"][0]["base_content"] = "alternative"
        with self.assertRaises(ValueError):
            edits.apply(doc, [dict(op="insert_subtitle", id="c", old="Hi", text="x", start=1, duration=.5)])
        del doc["materials"]["texts"][0]["base_content"]
        doc["materials"]["texts"][0]["translate_original_text"] = "Hi"
        out = edits.apply(doc, [dict(op="replace_text", id="c", old="Hi", text="新")])
        self.assertEqual(out["materials"]["texts"][-1]["translate_original_text"], "新")
        self.assertEqual(doc["materials"]["texts"][0]["translate_original_text"], "Hi")

    def test_native_slide_uses_private_animation_and_checks_local_files(self):
        doc = sample()
        doc["materials"]["material_animations"] = [dict(id="an", type="sticker_animation", animations=[])]
        for seg in doc["tracks"][1]["segments"]:
            seg["extra_material_refs"] = ["an"]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "6763470111253729803" / "cached"
            path.mkdir(parents=True)
            for file in ("config.json", "anim.prefab"):
                (path / file).touch()
            result = edits.apply(doc, [dict(op="slide_up", id="c", old="Hi", duration=.2, preset_dir=str(path))])
            c, d = result["tracks"][1]["segments"]
            self.assertNotEqual(c["extra_material_refs"], d["extra_material_refs"])
            self.assertEqual(result["materials"]["material_animations"][0]["animations"], [])
            self.assertEqual(result["materials"]["material_animations"][-1]["animations"][0]["duration"], 200000)
            (path / "anim.prefab").unlink()
            with self.assertRaisesRegex(ValueError, "preset_dir"):
                edits.apply(doc, [dict(op="slide_up", id="c", old="Hi", duration=.2, preset_dir=str(path))])


if __name__ == "__main__":
    unittest.main()
