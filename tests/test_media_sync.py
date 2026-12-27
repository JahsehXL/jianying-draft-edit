import copy
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import media_sync


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'ffmpeg/ffprobe required')
class MediaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name).resolve()
        def make(name, filters, codec):
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', filters, '-t', '2',
                            *codec, str(cls.dir / name)], check=True)
        make('old.mp4', 'color=c=red:s=64x48:r=25', ['-c:v', 'mpeg4'])
        make('new.mp4', 'color=c=blue:s=64x48:r=25', ['-c:v', 'mpeg4'])
        make('wrong.mp4', 'color=c=blue:s=96x48:r=25', ['-c:v', 'mpeg4'])
        make('old.wav', 'sine=frequency=440:sample_rate=44100', ['-c:a', 'pcm_s16le'])
        make('new.wav', 'sine=frequency=550:sample_rate=44100', ['-c:a', 'pcm_s16le'])
        make('wrong.wav', 'sine=frequency=550:sample_rate=48000', ['-c:a', 'pcm_s16le'])
        make('old.mp3', 'sine=frequency=440:sample_rate=44100', ['-c:a', 'libmp3lame'])
        make('new.mp3', 'sine=frequency=550:sample_rate=44100', ['-c:a', 'libmp3lame'])

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.job = self.dir / self._testMethodName
        (self.job / 'backup').mkdir(parents=True)
        self.root = self.dir / 'draft'
        self.root.mkdir(exist_ok=True)
        self.old = dict(id='old', local_material_id='local-old', type='video',
                        path=str(self.dir/'old.mp4'), width=64, height=48)
        self.new = dict(id='new', local_material_id='local-new', type='video',
                        path=str(self.dir/'new.mp4'), width=64, height=48, duration=2000000)
        seg = dict(id='s1', material_id='old', source_timerange=dict(start=0, duration=1000000),
                   target_timerange=dict(start=0, duration=1000000))
        self.original = dict(materials=dict(videos=[self.old], audios=[]), tracks=[dict(segments=[seg])])
        self.edited = copy.deepcopy(self.original)
        self.edited['tracks'][0]['segments'][0]['material_id'] = 'new'
        self.edited['materials']['videos'].append(self.new)
        self.meta = dict(draft_materials=[dict(type=0, value=[dict(id='local-old', file_Path=self.old['path'],
                                        duration=2000000, extra_info='old.mp4', md5='x')])],
                         draft_timeline_materials_size_=100000)
        self.write('draft_meta_info.json', self.meta)
        self.info = dict(root=str(self.root), before={'draft_meta_info.json':'hash'})

    def write(self, name, data):
        (self.job/'backup'/name).write_text(json.dumps(data), encoding='utf8')

    def test_verify_media_and_invalid_ranges(self):
        x = media_sync.verify(self.old, self.new, 0, 1000000, self.root)
        self.assertEqual(x['duration_us'], 2000000)
        for mat in [dict(self.new, path=str(self.dir/'wrong.mp4')), dict(self.new, path=self.old['path']),
                    dict(self.new, path=str(self.dir/'new.wav'))]:
            with self.assertRaises(ValueError): media_sync.verify(self.old, mat, 0, 1000000, self.root)
        with self.assertRaises(ValueError): media_sync.verify(self.old, self.new, 1500000, 1000000, self.root)
        with self.assertRaises(ValueError): media_sync.verify(dict(self.old, path='missing.mp4'), self.new, 0, 1, self.root)

    def test_extract_music_and_format(self):
        a = dict(type='extract_music', path=str(self.dir/'old.wav'))
        b = dict(type='music', path=str(self.dir/'new.wav'))
        self.assertEqual(media_sync.verify(a,b,0,1000000,self.root)['kind'], 'audio')
        with self.assertRaisesRegex(ValueError, 'sample rate'):
            media_sync.verify(a,dict(b,path=str(self.dir/'wrong.wav')),0,1,self.root)
        a = dict(type='extract_music', path=str(self.dir/'old.mp3'))
        b = dict(type='extract_music', path=str(self.dir/'new.mp3'))
        self.assertEqual(media_sync.verify(a,b,0,1000000,self.root)['kind'], 'audio')
        disguised = self.dir/'disguised.wav'
        shutil.copyfile(self.dir/'new.mp3', disguised)
        with self.assertRaisesRegex(ValueError, 'containers differ'):
            media_sync.verify(dict(type='extract_music', path=str(self.dir/'old.wav')),
                              dict(type='extract_music', path=str(disguised)),0,1,self.root)

    def test_clone_entry_preserves_shared_old(self):
        seg = copy.deepcopy(self.original['tracks'][0]['segments'][0]);seg['id']='s2'
        self.original['tracks'][0]['segments'].append(seg)
        self.edited['tracks'][0]['segments'].append(copy.deepcopy(seg))
        out = media_sync.sidecars(self.job,self.info,self.original,self.edited)['draft_meta_info.json']
        rows = out['draft_materials'][0]['value']
        self.assertEqual(rows[0], self.meta['draft_materials'][0]['value'][0])
        self.assertEqual(rows[1]['id'], 'local-new')
        self.assertEqual(Path(rows[1]['file_Path']), self.dir/'new.mp4')
        self.assertEqual(self.meta['draft_materials'][0]['value'].__len__(), 1)
        self.assertEqual(out['draft_timeline_materials_size_'], 100000+(self.dir/'new.mp4').stat().st_size)

    def test_existing_index_conflict_rejected(self):
        self.meta['draft_materials'][0]['value'].append(dict(id='local-new',file_Path=self.old['path']))
        self.write('draft_meta_info.json',self.meta)
        with self.assertRaisesRegex(ValueError,'conflicts'):
            media_sync.sidecars(self.job,self.info,self.original,self.edited)

    def test_existing_matching_index_reused(self):
        self.meta['draft_materials'][0]['value'].append(dict(id='local-new',file_Path=self.new['path']))
        self.write('draft_meta_info.json',self.meta)
        out = media_sync.sidecars(self.job,self.info,self.original,self.edited)['draft_meta_info.json']
        self.assertEqual(len(out['draft_materials'][0]['value']),2)
        self.assertEqual(out['draft_timeline_materials_size_'],100000)

    def test_invalid_metadata_and_agency_shared_rejected(self):
        self.write('draft_agency_info.json',dict(marterial=[dict(source_path=self.old['path'])]))
        self.info['before']['draft_agency_info.json'] = 'hash'
        with self.assertRaisesRegex(ValueError,'shared agency'):
            media_sync.sidecars(self.job,self.info,self.original,self.edited)
        self.write('draft_meta_info.json',dict(draft_materials=[]))
        with self.assertRaisesRegex(ValueError,'missing or ambiguous'):
            media_sync.sidecars(self.job,self.info,self.original,self.edited)

    def test_agency_exclusive_source_updated(self):
        self.edited['materials']['videos'] = [self.new]
        self.write('draft_agency_info.json',dict(marterial=[dict(source_path=self.old['path'])]))
        self.info['before']['draft_agency_info.json'] = 'hash'
        result = media_sync.sidecars(self.job,self.info,self.original,self.edited)
        self.assertEqual(result['draft_agency_info.json']['marterial'][0]['source_path'],
                         (self.dir/'new.mp4').as_posix())

    def test_different_source_hardlink_rejected(self):
        import os
        link = self.dir/'linked.mp4'
        try: os.link(self.old['path'],link)
        except OSError: self.skipTest('Hardlink unavailable')
        with self.assertRaisesRegex(ValueError,'distinct'):
            media_sync.verify(self.old,dict(self.new,path=str(link)),0,1,self.root)

    def test_nonreplacement_does_not_read_sidecars(self):
        self.assertEqual(media_sync.sidecars(self.job,dict(root=str(self.root),before={}),self.original,self.original),{})


if __name__ == '__main__': unittest.main()
