"""Validate local media and synchronize existing Jianying library sidecars."""
import copy
import json
import os
from fractions import Fraction
from pathlib import Path
import subprocess

import draft


def _path(value, root, required=True):
    if not isinstance(value, str) or not value or '\x00' in value:
        raise ValueError('Missing local media path')
    text = value.replace('\\', '/')
    if text.startswith('//') or '://' in text:
        raise ValueError('Remote media is not supported')
    p = Path(text)
    if '..' in p.parts or (p.anchor and not p.is_absolute()):
        raise ValueError('Invalid local media path')
    p = (Path(root).resolve() / p).resolve()
    if required and not p.is_file():
        raise ValueError('Local media is missing: ' + str(p))
    return p


def _kind(mat):
    kind = mat.get('type')
    if kind == 'video': return 'video'
    if kind in ('music', 'audio'): return 'audio'
    if kind == 'extract_music' and Path(mat.get('path', '')).suffix.lower() in {
            '.wav', '.mp3', '.m4a', '.aac', '.flac', '.ogg', '.opus', '.mp4', '.wma', '.aiff'}:
        return 'audio'
    if kind == 'photo': return 'photo'
    raise ValueError('Unsupported media type')


def _probe(path, kind):
    try:
        result = subprocess.run(['ffprobe', '-v', 'error', '-show_streams', '-show_format',
                                 '-of', 'json', str(path)], check=True, capture_output=True, timeout=90)
        data = json.loads(result.stdout)
        streams = [s for s in data['streams'] if s.get('codec_type') == kind]
        if len(streams) != 1:
            raise ValueError('Expected exactly one ' + kind + ' stream')
        stream = streams[0]
        if stream.get('duration_ts') is not None and stream.get('time_base'):
            duration = Fraction(int(stream['duration_ts'])) * Fraction(stream['time_base'])
        else:
            duration = Fraction(str(stream.get('duration') or data['format']['duration']))
        us = int(duration * 1000000)
        if us <= 0: raise ValueError('Missing positive stream duration')
        container = data.get('format', {}).get('format_name')
        if not isinstance(container, str) or not container:
            raise ValueError('Missing container format')
        return stream, us, frozenset(container.split(','))
    except (subprocess.SubprocessError, OSError, KeyError, TypeError, ZeroDivisionError) as e:
        raise ValueError('Cannot inspect media using ffprobe: ' + str(path)) from e


def verify(old_material, new_material, start_us, duration_us, root):
    """Check two independent local media sources and the requested new range."""
    oldkind, newkind = _kind(old_material), _kind(new_material)
    if oldkind != newkind or oldkind == 'photo':
        raise ValueError('Expected matching audio or video media')
    old, new = _path(old_material.get('path'), root), _path(new_material.get('path'), root)
    if old == new or os.path.samefile(old, new):
        raise ValueError('Replacement must be a distinct local file')
    if not old.suffix or old.suffix.lower() != new.suffix.lower():
        raise ValueError('Media containers must match')
    oldstream, oldduration, oldcontainer = _probe(old, oldkind)
    newstream, newduration, newcontainer = _probe(new, newkind)
    if oldcontainer != newcontainer:
        raise ValueError('Detected media containers differ')
    if oldkind == 'video':
        dimensions = (oldstream.get('width'), oldstream.get('height'))
        if (not all(isinstance(x, int) and x > 0 for x in dimensions)
                or dimensions != (newstream.get('width'), newstream.get('height'))
                or (old_material.get('width'), old_material.get('height')) != dimensions
                or (new_material.get('width'), new_material.get('height')) != dimensions):
            raise ValueError('Video dimensions do not match')
        if not oldstream.get('pix_fmt') or oldstream.get('pix_fmt') != newstream.get('pix_fmt'):
            raise ValueError('Video pixel formats do not match')
    else:
        fmt = (oldstream.get('sample_rate'), oldstream.get('channels'))
        if not all(fmt) or fmt != (newstream.get('sample_rate'), newstream.get('channels')):
            raise ValueError('Audio sample rate or channel count differs')
    if (type(start_us) is not int or type(duration_us) is not int or start_us < 0
            or duration_us <= 0 or start_us + duration_us > newduration):
        raise ValueError('Requested source range exceeds the actual stream')
    return dict(kind=oldkind, path=new.as_posix(), old_path=old.as_posix(),
                duration_us=newduration, old_duration_us=oldduration)


def _items(doc):
    result = {}
    for group in ('videos', 'audios'):
        for mat in doc.get('materials', {}).get(group, []):
            mid = mat.get('id')
            if not mid or mid in result: raise ValueError('Ambiguous media material ID')
            result[mid] = mat
    return result


def _segs(doc):
    result = {}
    for seg in draft.segments(doc):
        sid = seg.get('id')
        if not sid or sid in result: raise ValueError('Ambiguous segment ID')
        result[sid] = seg
    return result


def _samepath(a, b, root):
    return _path(a, root, False) == _path(b, root, False)


def sidecars(job, info, original, edited):
    """Return updated existing library sidecars for verified AV replacements."""
    root = Path(info['root'])
    oldm, newm, oldseg, newseg = _items(original), _items(edited), _segs(original), _segs(edited)
    for sid in newseg.keys() - oldseg.keys():
        material = newm.get(newseg[sid].get('material_id'))
        if material and material['id'] not in oldm:
            raise ValueError('New audio/video segments require media library synchronization')
    changes = {}
    for sid in oldseg.keys() & newseg.keys():
        before, after = oldseg[sid], newseg[sid]
        a, b = oldm.get(before['material_id']), newm.get(after['material_id'])
        if a is None and b is None: continue
        if a is None or b is None:
            raise ValueError('Changing between media and non-media segments is unsupported')
        if a.get('path') == b.get('path'): continue
        if before.get('speed', 1) != 1 or after.get('speed', 1) != 1 or before.get('reverse') or after.get('reverse'):
            raise ValueError('Review retimed or reversed replacements separately')
        sr = after.get('source_timerange') or {}
        if a.get("type") == "photo":
            from PIL import Image
            old, new = _path(a["path"],root), _path(b["path"],root)
            if b.get("type") != "photo" or os.path.samefile(old,new):
                raise ValueError("Select a distinct replacement photo")
            with Image.open(new) as image:
                if image.size != (b.get("width"),b.get("height")) or getattr(image,"is_animated",False):
                    raise ValueError("Image dimensions changed or animated image selected")
                image.verify()
            result = dict(path=new.as_posix(),old_path=old.as_posix(),duration_us=b["duration"])
        else:
            result = verify(a, b, sr.get("start", 0), sr.get("duration"), root)
        if sr['duration'] != after['target_timerange']['duration']:
            raise ValueError('Source and target duration must match')
        if b.get('duration') != result['duration_us']:
            raise ValueError('New media duration must match ffprobe stream duration')
        key = (a['id'], b['id'])
        if key in changes and changes[key][2]['path'] != result['path']:
            raise ValueError('Ambiguous replacement')
        changes[key] = a, b, result
    if not changes: return {}
    meta_path = 'draft_meta_info.json'
    if meta_path not in info['before']:
        raise ValueError('Media replacement requires existing draft metadata')
    try:
        meta = draft.read(Path(job) / 'backup' / meta_path)
        groups = meta['draft_materials']
        if not isinstance(groups, list): raise ValueError('Invalid media library')
        entries = [(g, x) for g in groups for x in g['value'] if isinstance(x, dict)]
    except (UnicodeError, json.JSONDecodeError, KeyError, TypeError) as e:
        raise ValueError('Media library is unreadable or unsupported') from e
    agency_path = 'draft_agency_info.json'
    agency = None
    if agency_path in info['before'] and (Path(job)/'backup'/agency_path).stat().st_size:
        try:
            agency = draft.read(Path(job) / 'backup' / agency_path)
            if not isinstance(agency.get('marterial', []), list): raise ValueError('Invalid agency metadata')
        except (UnicodeError, json.JSONDecodeError) as e:
            raise ValueError('Agency metadata is unreadable') from e
    agency_changed = False
    for old, new, probe in changes.values():
        oldid, newid = old.get('local_material_id'), new.get('local_material_id')
        if not oldid or not newid:
            raise ValueError('Replacement needs nonempty media library IDs')
        matches = [(g, e) for g, e in entries if e.get('id') == oldid]
        if len(matches) != 1 or not _samepath(matches[0][1].get('file_Path'), probe['old_path'], root):
            raise ValueError('Old media library entry is missing or ambiguous')
        group, oldentry = matches[0]
        newmatches = [(g, e) for g, e in entries if e.get('id') == newid]
        old_retained = any(m.get('local_material_id') == oldid and m.get('path') == old.get('path')
                           for m in newm.values())
        if newid == oldid:
            if old_retained: raise ValueError('Shared old media needs a distinct library ID')
            entry = oldentry
            delta = Path(probe['path']).stat().st_size - Path(probe['old_path']).stat().st_size
        elif newmatches:
            if len(newmatches) != 1 or not _samepath(newmatches[0][1].get('file_Path'), probe['path'], root):
                raise ValueError('New media library ID conflicts')
            entry = newmatches[0][1]
            delta = 0
        else:
            if any(e.get('file_Path') and _samepath(e['file_Path'], probe['path'], root) for _, e in entries):
                raise ValueError('Replacement path has another library ID')
            entry = copy.deepcopy(oldentry)
            entry['id'] = newid
            group['value'].append(entry)
            entries.append((group, entry))
            delta = Path(probe['path']).stat().st_size
        entry.update(file_Path=probe['path'], extra_info=Path(probe['path']).name,
                     duration=probe['duration_us'], md5='', roughcut_time_range=dict(start=0, duration=probe['duration_us']))
        if new.get("type") in ("photo","video"):
            entry.update(width=new["width"],height=new["height"])
        size = meta.get('draft_timeline_materials_size_')
        if size is not None:
            if type(size) is not int or size < 0 or size + delta < 0: raise ValueError('Invalid library size')
            if size: meta['draft_timeline_materials_size_'] = size + delta
        if agency:
            hits = [e for e in agency.get('marterial', []) if isinstance(e, dict) and e.get('source_path')
                    and _samepath(e['source_path'], probe['old_path'], root)]
            if hits and (old_retained or len(hits) != 1):
                raise ValueError('Cannot safely synchronize shared agency source')
            for e in hits:
                e['source_path'] = probe['path']; agency_changed = True
    result = {meta_path: meta}
    if agency_changed: result[agency_path] = agency
    return result
