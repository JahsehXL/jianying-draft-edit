import copy
import json
import unittest
from unittest.mock import patch

import edits


def sample():
    clip = dict(scale=dict(x=1, y=1), transform=dict(x=0, y=0), alpha=1)
    first = dict(id="a", material_id="v", volume=1, clip=clip,
                 target_timerange=dict(start=0, duration=1000000),
                 source_timerange=dict(start=2000000, duration=1000000))
    second = dict(copy.deepcopy(first), id="b", target_timerange=dict(start=1000000, duration=1000000))
    title = dict(id="c", material_id="t", target_timerange=dict(start=0, duration=500000))
    subtitle = dict(title, id="d", target_timerange=dict(start=500000, duration=500000))
    mat = dict(id="t", type="text", content='{"text":"Hi","styles":[{"range":[0,2],"size":7}]}')
    return dict(fps=30, duration=3000000, canvas_config=dict(width=1920, height=1080),
                materials=dict(videos=[dict(id="v", type="video", duration=4000000, path="example.mp4")],
                               texts=[mat]),
                tracks=[dict(type="mixed", segments=[first, second]),
                        dict(type="mixed", segments=[title, subtitle])])


class EditTests(unittest.TestCase):
    def test_batch_controls_and_no_original_mutation(self):
        base = sample()
        result = edits.apply(base, [
            dict(op="transform", id="a", scale=1.3, x=.25, opacity=.8),
            dict(op="gain", id="a", db=-6),
            dict(op="move", id="b", start=2),
            dict(op="trim", id="a", start=.1, duration=.8),
        ])
        a, b = result["tracks"][0]["segments"]
        self.assertEqual(a["clip"]["scale"], {"x": 1.3, "y": 1.3})
        self.assertEqual(a["clip"]["transform"], {"x": .25, "y": 0})
        self.assertEqual(a["clip"]["alpha"], .8)
        self.assertAlmostEqual(a["volume"], .5011872336)
        self.assertEqual(a["target_timerange"], dict(start=0, duration=800000))
        self.assertEqual(a["source_timerange"], dict(start=2100000, duration=800000))
        self.assertEqual(b["target_timerange"]["start"], 2000000)
        self.assertEqual(base, sample())

    def test_swap_and_rollback_on_collision(self):
        base = sample()
        result = edits.apply(base, [dict(op="move", id="a", start=1), dict(op="move", id="b", start=0)])
        self.assertEqual([s["id"] for s in result["tracks"][0]["segments"]], ["b", "a"])
        with self.assertRaisesRegex(ValueError, "overlap"):
            edits.apply(base, [dict(op="gain", id="b", db=-1), dict(op="move", id="b", start=.1)])
        self.assertEqual(base, sample())

    def test_copy_shared_title_and_remove_single_instance(self):
        base = sample()
        result = edits.apply(base, [dict(op="replace_text", id="c", text="新的标题"),
                                    dict(op="remove", id="d")])
        c, = result["tracks"][1]["segments"]
        original, added = result["materials"]["texts"]
        self.assertEqual(c["material_id"], added["id"])
        self.assertEqual(original, base["materials"]["texts"][0])
        payload = json.loads(added["content"])
        self.assertEqual(payload, {"text": "新的标题", "styles": [{"range": [0, 4], "size": 7}]})

    def test_transition_and_word_timing(self):
        base = sample()
        base["materials"]["transitions"] = [{"id": "tr", "type": "transition"}]
        base["tracks"][0]["segments"][0]["extra_material_refs"] = ["tr"]
        with self.assertRaisesRegex(ValueError, "transition"):
            edits.apply(base, [dict(op="remove", id="b")])
        base["materials"]["texts"][0]["words"] = {"start": [0]}
        with self.assertRaisesRegex(ValueError, "word timing"):
            edits.apply(base, [dict(op="replace_text", id="c", text="Title")])

    def test_invalid_operation_fields_and_values(self):
        base = sample()
        cases = [
            dict(op="zoom", id="a", points=[[0, 1], [float("inf"), 1.2]]),
            dict(op="transform", id="a", opacity=True),
            dict(op="gain", id="a", amount=-3),
            dict(op="move", id="a", start=3),
            dict(op="trim", id="a", start=.8, duration=.4),
        ]
        for operation in cases:
            with self.subTest(operation=operation), self.assertRaises(ValueError):
                edits.apply(base, [operation])

    def test_zoom_uses_clip_relative_microseconds(self):
        with patch.object(edits.draft, "add_zoom") as mock:
            edits.apply(sample(), [dict(op="zoom", id="a", points=[[0, 1], [.3, 1.1]])])
            self.assertEqual(mock.call_args.args[1], [(0, 1), (300000, 1.1)])

    def test_add_text_and_zoom_real_library(self):
        try:
            import pyJianYingDraft
        except ImportError:
            self.skipTest("pyJianYingDraft is required for generation")
        result = edits.apply(sample(), [
            dict(op="add_text", text="新标题", start=1, duration=.5, track="New", y=-.4),
            dict(op="zoom", id="a", points=[[0, 1], [.5, 1.1]]),
        ])
        self.assertEqual(result["tracks"][-1]["name"], "New")
        curve, = result["tracks"][0]["segments"][0]["common_keyframes"]
        self.assertEqual([k["time_offset"] for k in curve["keyframe_list"]], [2000000, 2500000])

    def test_transform_rejects_audio_and_trim_text_and_deepcopy(self):
        base = sample()
        base["materials"]["audios"] = [dict(id="aud", type="music", duration=2000000, path="bgm.wav")]
        base["tracks"].append(dict(type="audio", segments=[
            dict(id="au", material_id="aud", volume=1, clip=dict(scale=dict(x=1, y=1)),
                 target_timerange=dict(start=0, duration=1000000),
                 source_timerange=dict(start=0, duration=1000000)),
        ]))
        with self.assertRaises(ValueError):
            edits.apply(base, [dict(op="transform", id="au", scale=1.2)])
        trimmed = edits.apply(base, [
            dict(op="trim", id="au", start=.2, duration=.5),
            dict(op="trim", id="c", start=.1, duration=.3),
        ])
        self.assertEqual(trimmed["tracks"][2]["segments"][0]["source_timerange"],
                         dict(start=200000, duration=500000))
        self.assertEqual(trimmed["tracks"][1]["segments"][0]["target_timerange"]["duration"], 300000)
        base["materials"]["texts"][0]["meta"] = {"tags": ["orig"]}
        replaced = edits.apply(base, [dict(op="replace_text", id="c", text="改后")])
        replaced["materials"]["texts"][1]["meta"]["tags"].append("mut")
        self.assertEqual(replaced["materials"]["texts"][0]["meta"]["tags"], ["orig"])


if __name__ == "__main__":
    unittest.main()
