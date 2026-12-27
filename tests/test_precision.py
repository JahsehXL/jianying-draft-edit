import json
import tempfile
import unittest
from pathlib import Path

import precision
from test_edits import sample


class PrecisionTests(unittest.TestCase):
    def test_shared_subtitle_and_guards(self):
        doc = sample()
        op = dict(op='frame_text', id='c', old='Hi', old_frames=[0, 15], fps=30, text='Changed')
        result = precision.apply(doc, op, '.')
        texts = {m['id']: json.loads(m['content'])['text'] for m in result['materials']['texts']}
        a, b = result['tracks'][1]['segments']
        self.assertEqual((texts[a['material_id']], texts[b['material_id']]), ('Changed', 'Hi'))
        for changes in (dict(old='wrong'), dict(old_frames=[1, 15]), dict(id='missing'), dict(fps=24)):
            with self.assertRaises(ValueError):
                precision.apply(doc, dict(op, **changes), '.')

    def test_timing_and_fractional_rate(self):
        doc = sample()
        doc['fps'] = 29.97
        seg = doc['tracks'][1]['segments'][0]
        seg['target_timerange'] = dict(start=1001000, duration=1001000)
        doc['tracks'][1]['segments'].pop()
        result = precision.apply(doc, dict(op='frame_timing', id='c', old='Hi',
            fps='30000/1001', old_frames=[30, 60], frames=[0, 15]), '.')
        self.assertEqual(result['tracks'][1]['segments'][0]['target_timerange'],
                         dict(start=0, duration=500500))
        with self.assertRaises(ValueError):
            precision.apply(doc, dict(op='frame_timing', id='c', old='Hi',
                fps='30000/1001', old_frames=[30, 59], frames=[0, 15]), '.')

    def test_volume_and_overlap_guard(self):
        doc = sample()
        gain = dict(op='frame_gain', id='a', old='example.mp4', old_frames=[0, 30], fps=30, gain=0.25)
        self.assertEqual(precision.apply(doc, gain, '.') ['tracks'][0]['segments'][0]['volume'], .25)
        with self.assertRaises(ValueError):
            precision.apply(doc, dict(gain, gain=True), '.')
        with self.assertRaises(ValueError):
            precision.apply(doc, dict(op='frame_timing', id='c', old='Hi', old_frames=[0, 15],
                fps=30, frames=[0, 20]), '.')

    def test_locate_only_direct_children(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'Project' / 'nested').mkdir(parents=True)
            (root / 'Project' / 'draft_content.json').write_text('{}')
            (root / 'Project' / 'nested' / 'draft_content.json').write_text('{}')
            self.assertEqual(precision.locate(root, 'project'), [str((root / 'Project').resolve())])
            self.assertEqual(precision.locate(root, 'nested'), [])


if __name__ == '__main__':
    unittest.main()
