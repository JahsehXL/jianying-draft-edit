import copy
from pathlib import Path
import unittest
import draft
import review
import review_audio


def sample():
    seg = dict(id="s", material_id="m", target_timerange=dict(start=0, duration=1000000),
               clip=dict(scale=dict(x=1, y=1), transform=dict(x=0, y=0)))
    mat = dict(id="m", type="text", content='{"text":"Title","styles":[{"size":5}]}')
    return dict(fps=30, duration=1000000, materials=dict(texts=[mat]),
                tracks=[dict(type="text", segments=[seg])])


class TestReview(unittest.TestCase):
    def test_scale_and_protection(self):
        doc = sample()
        rows = review.v.flatten(doc, set())
        flags = [dict(id="s", code="small_text")]
        for protected in [set(), {"s"}]:
            new, edits = review.propose(doc, rows, flags, ["titles"], 1, protected)
            self.assertEqual(bool(edits), not protected)
            self.assertEqual(doc == new, bool(protected))
        self.assertEqual(doc, sample())

    def test_dangling_reference(self):
        doc = sample()
        doc["materials"]["texts"].clear()
        with self.assertRaises(ValueError):
            draft.check(doc)

    def test_duplicate_id(self):
        doc = sample()
        doc["tracks"].append(copy.deepcopy(doc["tracks"][0]))
        with self.assertRaises(ValueError):
            review.structure(doc, [])
        with self.assertRaises(ValueError):
            draft.check(doc)

    def test_nested_subtitle(self):
        doc = sample()
        child = sample()
        child["materials"]["texts"][0]["type"] = "subtitle"
        doc["materials"]["drafts"] = [dict(id="nested", draft=child)]
        doc["tracks"][0]["segments"][0]["material_id"] = "nested"
        rows = review.v.flatten(doc, set())
        self.assertFalse(rows[0]["top"])
        self.assertEqual(rows[0]["kind"], "subtitle")

    def test_type_guards_and_audio_traversal(self):
        doc = sample()
        doc["fps"] = None
        with self.assertRaises(ValueError):
            draft.check(doc)
        doc = sample()
        doc["tracks"][0]["segments"][0]["volume"] = True
        with self.assertRaises(ValueError):
            draft.check(doc)
        self.assertIsNone(review_audio.local_media("../secret.wav", Path(".")))
