import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import transaction


class TransactionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name).resolve()
        self.root, self.job = self.dir / 'draft', self.dir / 'job'
        self.root.mkdir()
        self.doc = dict(id='timeline', duration=1000000, fps=30, tracks=[], materials={'drafts': []})
        self.main = self.root / 'draft_content.json'
        self.main.write_text(json.dumps(self.doc), encoding='utf8')
        self.mirror = self.root / 'Timelines' / 'timeline' / 'draft_content.json'
        self.mirror.parent.mkdir(parents=True)
        self.mirror.write_bytes(self.main.read_bytes())
        (self.root / 'media.txt').write_text('media')
        self.original = self.main.read_bytes()
        self.edited = self.dir / 'edited.json'
        self.edited.write_text(json.dumps(dict(self.doc, name='Edited')), encoding='utf8')

    def setup_stage(self):
        transaction.prepare(self.root, self.job)
        return transaction.stage(self.root, self.job, self.edited)['token']

    def test_apply_and_exact_restore(self):
        token = self.setup_stage()
        transaction.apply(self.root, self.job, token)
        self.assertEqual(json.loads(self.main.read_bytes())['name'], 'Edited')
        self.assertEqual(self.main.read_bytes(), self.mirror.read_bytes())
        transaction.restore(self.root, self.job, token)
        self.assertEqual(self.main.read_bytes(), self.original)
        self.assertEqual(self.mirror.read_bytes(), self.original)
        self.assertEqual((self.root / 'media.txt').read_text(), 'media')

    def test_draft_changed_after_staging(self):
        token = self.setup_stage()
        (self.root / 'media.txt').write_text('changed')
        with self.assertRaisesRegex(ValueError, 'changed'):
            transaction.apply(self.root, self.job, token)
        self.assertEqual(self.main.read_bytes(), self.original)

    def test_restore_rejects_intervening_change(self):
        token = self.setup_stage()
        transaction.apply(self.root, self.job, token)
        self.main.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'changed'):
            transaction.restore(self.root, self.job, token)
        self.assertEqual(self.main.read_text(), '{}')

    def test_mirror_inconsistent(self):
        self.mirror.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'differ'):
            transaction.prepare(self.root, self.job)
        self.assertFalse(self.job.exists())

    def test_rejects_modified_nested_draft(self):
        transaction.prepare(self.root, self.job)
        doc = dict(self.doc, materials={'drafts': [{'id': 'sub', 'draft': self.doc}]})
        self.edited.write_text(json.dumps(doc))
        with self.assertRaisesRegex(ValueError, 'Nested draft'):
            transaction.stage(self.root, self.job, self.edited)

    def test_rollback_on_second_write_failure(self):
        token = self.setup_stage()
        original = transaction._replace
        calls = []
        def fail_second(path, source):
            calls.append(path)
            if len(calls) == 2:
                raise OSError('simulated failure')
            return original(path, source)
        with patch.object(transaction, '_replace', side_effect=fail_second):
            with self.assertRaisesRegex(OSError, 'simulated'):
                transaction.apply(self.root, self.job, token)
        self.assertEqual(self.main.read_bytes(), self.original)
        self.assertEqual(self.mirror.read_bytes(), self.original)

    def test_lock_and_wrong_token(self):
        token = self.setup_stage()
        with self.assertRaises(ValueError):
            transaction.apply(self.root, self.job, 'wrong')
        (self.root / '.locked').touch()
        with self.assertRaises(ValueError):
            transaction.apply(self.root, self.job, token)
        self.assertEqual(self.main.read_bytes(), self.original)

    def test_staged_file_tampering(self):
        token = self.setup_stage()
        (self.job / 'staged.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'Staged'):
            transaction.apply(self.root, self.job, token)

    def test_new_empty_directory_blocks_apply(self):
        token = self.setup_stage()
        (self.root / 'newdir').mkdir()
        with self.assertRaisesRegex(ValueError, 'changed'):
            transaction.apply(self.root, self.job, token)
        self.assertEqual(self.main.read_bytes(), self.original)


    def test_active_layout_and_template(self):
        layout = self.root/"timeline_layout.json"
        layout.write_text(json.dumps(dict(activeTimeline="different")))
        with self.assertRaisesRegex(ValueError, "layout"):
            transaction.prepare(self.root, self.job)
        layout.write_text(json.dumps(dict(activeTimeline="timeline")))
        tmp = self.mirror.with_name("template-2.tmp")
        tmp.write_bytes(self.original)
        token = self.setup_stage()
        transaction.apply(self.root, self.job, token)
        self.assertEqual(tmp.read_bytes(), self.main.read_bytes())
        transaction.restore(self.root, self.job, token)
        self.assertEqual(tmp.read_bytes(), self.original)

    def test_interrupted_publication_restore(self):
        token = self.setup_stage()
        info = transaction._read_manifest(self.job, self.root)
        transaction._write_manifest(self.job, dict(info, state="writing"))
        self.main.write_bytes((self.job/"staged.json").read_bytes())
        transaction.restore(self.root, self.job, token)
        self.assertEqual(self.main.read_bytes(), self.original)
        self.assertEqual(self.mirror.read_bytes(), self.original)

    def test_changed_manifest_after_review(self):
        token = self.setup_stage()
        info = transaction._read_manifest(self.job, self.root)
        info["outputs"]["media.txt"] = info["outputs"][transaction.MAIN]
        transaction._write_manifest(self.job, info)
        with self.assertRaises(ValueError):
            transaction.apply(self.root, self.job, token)
        self.assertEqual(self.main.read_bytes(), self.original)


if __name__ == '__main__':
    unittest.main()
