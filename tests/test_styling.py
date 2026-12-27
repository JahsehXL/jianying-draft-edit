import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pyJianYingDraft as j
import styling
from test_edits import sample


class StylingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def asset(self, choice, animation=False):
        p = Path(self.tmp.name) / choice.value.resource_id / "cache"
        p.mkdir(parents=True, exist_ok=True)
        for name in (["config.json", "anim.prefab"] if animation else ["data"]):
            (p / name).write_text("sample", encoding="utf8")
        return str(p)

    def free(self, enum):
        return next(m for m in enum if not m.value.is_vip)

    def test_filter_and_video_effect_preserve_original_and_previous(self):
        doc = sample()
        before = copy.deepcopy(doc)
        f = self.free(j.FilterType)
        e = self.free(j.VideoSceneEffectType)
        with_filter = styling.apply(doc, dict(op="filter", id="a", name=f.name, resource_path=self.asset(f), intensity=35))
        with_effect = styling.apply(with_filter, dict(op="video_effect", id="a", name=e.name, resource_path=self.asset(e)))
        self.assertEqual(doc, before)
        self.assertEqual(with_effect["materials"]["filters"][0]["value"], .35)
        self.assertEqual(len(with_effect["tracks"][0]["segments"][0]["extra_material_refs"]), 2)
        with self.assertRaises(ValueError):
            styling.apply(doc, dict(op="filter", id="a", name=f.name, resource_path="missing"))

    def test_uncached_requires_explicit_opt_in_and_keeps_id(self):
        doc = sample()
        f = self.free(j.FilterType)
        op = dict(op="filter", id="a", name=f.name)
        with self.assertRaises(ValueError):
            styling.apply(doc, op)
        out = styling.apply(doc, dict(op, allow_uncached=True))
        resource = out["materials"]["filters"][0]
        self.assertEqual(resource["resource_id"], f.value.resource_id)
        self.assertNotIn("path", resource)
        with self.assertRaises(ValueError):
            styling.apply(doc, dict(op, allow_uncached=True, resource_path="missing"))
        with self.assertRaises(ValueError):
            styling.apply(doc, dict(op, allow_uncached=1))

    def test_transition_requires_adjacent_and_no_duplicate(self):
        doc = sample()
        choice = self.free(j.TransitionType)
        op = dict(op="transition", id="a", name=choice.name, resource_path=self.asset(choice), duration=.4)
        out = styling.apply(doc, op)
        self.assertEqual(out["materials"]["transitions"][0]["duration"], 400000)
        with self.assertRaises(ValueError):
            styling.apply(out, op)
        doc["tracks"][0]["segments"][1]["target_timerange"]["start"] = 1100000
        with self.assertRaises(ValueError):
            styling.apply(doc, op)

    def test_text_animations_clone_shared_slot(self):
        doc = sample()
        doc["materials"]["material_animations"] = [dict(id="old", type="sticker_animation", animations=[])]
        for s in doc["tracks"][1]["segments"]:
            s["extra_material_refs"] = ["old"]
        choice = self.free(j.TextIntro)
        op = dict(op="text_animation", id="c", phase="in", name=choice.name,
                  resource_path=self.asset(choice, True), duration=.2)
        out = styling.apply(doc, op)
        self.assertEqual(out["tracks"][1]["segments"][1]["extra_material_refs"], ["old"])
        self.assertEqual(out["materials"]["material_animations"][0]["animations"], [])
        self.assertEqual(out["materials"]["material_animations"][-1]["animations"][0]["type"], "in")
        with self.assertRaises(ValueError):
            styling.apply(out, op)
        choice_out = self.free(j.TextOutro)
        op_out = dict(op="text_animation", id="c", phase="out", name=choice_out.name,
                      resource_path=self.asset(choice_out, True), duration=.4)
        with self.assertRaisesRegex(ValueError, "overlap"):
            styling.apply(out, op_out)
        op_out["duration"] = .2
        both = styling.apply(out, op_out)
        self.assertEqual([a["type"] for a in both["materials"]["material_animations"][-1]["animations"]], ["in", "out"])

    def test_flower_checks_vip_and_local_resource(self):
        doc = sample()
        p = Path(self.tmp.name) / "123" / "cached"
        p.mkdir(parents=True)
        (p / "data").write_text("sample")
        op = dict(op="flower", id="c", name="示例", resource_path=str(p))
        class FakeCatalog:
            @staticmethod
            def exact(kind, name):
                return dict(resource_id="123", effect_id="123", vip=False)
        with patch.dict("sys.modules", {"catalog": FakeCatalog}):
            out = styling.apply(doc, op)
            self.assertEqual(out["materials"]["filters"][0]["type"], "text_effect")
            with self.assertRaises(ValueError):
                styling.apply(out, op)


if __name__ == "__main__":
    unittest.main()
