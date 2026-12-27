"""Frame-addressed edits and bounded, read-only draft discovery."""
import copy
from fractions import Fraction
import json
import math
from pathlib import Path, PureWindowsPath

import draft
import edits

OPS = {
    'frame_timing': 'id, old, old_frames, fps, frames; half-open frame ranges; move AV or resize simple static text.',
    'frame_gain': 'id, old, old_frames, fps, gain; absolute linear volume 0–10.',
    'frame_text': 'id, old, old_frames, fps, text; replace simple static text.',
}


def _rate(doc, value):
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError('fps must be a verified frame rate')
    try:
        rate = Fraction(str(value))
    except (ValueError, ZeroDivisionError, OverflowError):
        raise ValueError('Invalid fps') from None
    if not 0 < rate <= 240:
        raise ValueError('fps outside supported range')
    existing = doc.get('fps')
    if existing is not None:
        if type(existing) not in (int, float) or not math.isfinite(existing) or abs(float(rate) - existing) >= .001:
            raise ValueError('fps differs from project')
    return rate


def _bounds(pair, rate):
    if (not isinstance(pair, list) or len(pair) != 2 or
            any(type(x) is not int for x in pair) or not 0 <= pair[0] < pair[1] or pair[1] > 2400000000):
        raise ValueError('Expected a nonempty half-open frame range')
    return tuple(int(Fraction(x * 1000000, 1) / rate) for x in pair)


def _label(group, mat):
    if group == 'texts':
        return json.loads(mat['content'])['text']
    if group in ('videos', 'audios') and isinstance(mat.get('path'), str) and mat['path']:
        return PureWindowsPath(mat['path']).name
    raise ValueError('Unsupported material for guarded edit')


def apply(doc, op, root):
    """Return an edited copy; all identity and timing guards apply before editing."""
    if not isinstance(op, dict) or op.get('op') not in OPS:
        raise ValueError('Unknown precision operation')
    action = op['op']
    fields = {'op', 'id', 'old', 'old_frames', 'fps',
              {'frame_timing': 'frames', 'frame_gain': 'gain', 'frame_text': 'text'}[action]}
    if set(op) != fields:
        raise ValueError('Missing or unsupported precision operation fields')
    draft.check(doc)
    rate = _rate(doc, op['fps'])
    track, seg = edits._find_segment(doc, op['id'])
    materials = edits._materials(doc)
    group, mat = materials[seg['material_id']]
    if not isinstance(op['old'], str) or _label(group, mat) != op['old']:
        raise ValueError('Original content does not match old')
    start, end = _bounds(op['old_frames'], rate)
    old = seg['target_timerange']
    if abs(start - old['start']) > 1 or abs(end - old['start'] - old['duration']) > 1:
        raise ValueError('Original timing does not match old_frames')
    if action == 'frame_text':
        return edits.apply(doc, [dict(op='replace_text', id=op['id'], old=op['old'], text=op['text'])])
    if action == 'frame_gain':
        gain = op['gain']
        if type(gain) not in (int, float) or not math.isfinite(gain) or not 0 <= gain <= 10:
            raise ValueError('gain must be a finite linear volume from 0 to 10')
        # Reuse the existing safety checks without applying a relative change.
        new = edits.apply(doc, [dict(op='gain', id=op['id'], db=0)])
        edits._find_segment(new, op['id'])[1]['volume'] = float(gain)
        return new
    first, last = _bounds(op['frames'], rate)
    edits._transition_guard(track, seg, materials)
    if edits._animated(seg):
        raise ValueError('Timing edit needs a segment without keyframes')
    length = last - first
    if group in ('videos', 'audios'):
        if abs(length - old['duration']) > 1:
            raise ValueError('AV timing may only move a clip without changing duration')
        # Keep exact media duration; adjacent frame conversions can differ by 1 us.
        return edits.apply(doc, [dict(op='move', id=op['id'], start=first / 1000000)])
    if group != 'texts' or seg.get('source_timerange') is not None:
        raise ValueError('Timing needs a simple static text or AV segment')
    edits._expect_text(group, mat, op['old'])
    for ref in seg.get('extra_material_refs', []):
        kind, data = materials[ref]
        if kind == "speeds" and data.get("speed") == 1 and not data.get("curve_speed"):
            continue
        if kind == "material_animations" and edits._empty_slot(data):
            continue
        raise ValueError('Text timing with linked effects requires manual review')
    before = edits._overlaps(doc)
    new = copy.deepcopy(doc)
    newtrack, newseg = edits._find_segment(new, op['id'])
    newseg['target_timerange'] = dict(start=first, duration=length)
    newtrack['segments'].sort(key=lambda item: item['target_timerange']['start'])
    for key, overlap in edits._overlaps(new).items():
        if overlap > before.get(key, 0) + 2:
            raise ValueError('New or enlarged same-track overlap')
    draft.check(new)
    return new


def locate(root, query):
    """Find a supplied directory or immediate children, without recursive scanning."""
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError('root must be an existing non-symlink directory')
    if not isinstance(query, str) or not query.strip():
        raise ValueError('query must be nonempty')
    found = []
    for path in [root, *root.iterdir()]:
        if path.is_symlink() or not path.is_dir() or not (path / 'draft_content.json').is_file():
            continue
        if query.casefold() in path.name.casefold():
            found.append(str(path.resolve()))
    return sorted(found)

def apply_plan(doc, plan, root):
    """Translate a checked, frame-based edits plan. Never writes a live project."""
    import native_ops
    allowed = {"subtitle":{"text","frames","rise_ms","preset_dir"}, "insert_subtitle":{"text","frames"},
               "timing":{"frames"}, "replace":{"path","frames","source_us"}, "volume":{"gain"}}
    if (not isinstance(plan,dict) or plan.keys()-{"fps","edits"} or
            not isinstance(plan.get("edits"),list) or not plan["edits"]):
        raise ValueError("Expected a nonempty edits list and optional fps")
    rate = plan.get("fps",doc.get("fps"))
    if rate is not None:
        _rate(doc,rate)
    work = copy.deepcopy(doc)
    for i, step in enumerate(plan["edits"]):
        try:
            action, sid, old = step["op"],step["segment"],step["old"]
            if action not in allowed or step.keys()-{"segment","op","old"}-allowed[action]:
                raise ValueError("Unknown plan fields")
            track, seg = edits._find_segment(work,sid)
            mats = edits._materials(work)
            group, mat = mats[seg["material_id"]]
            if not isinstance(old,str) or old != _label(group,mat):
                raise ValueError("Original content does not match old")
            if "frames" in step or action=="replace":
                fps = _rate(work, rate)
            if "frames" in step:
                first,last = _bounds(step["frames"],fps)
                start,duration = first/1e6,(last-first)/1e6
            if action == "insert_subtitle":
                if "frames" not in step:
                    raise ValueError("Missing frames")
                work = edits.apply(work,[dict(op=action,id=sid,old=old,text=step["text"],
                                             start=start,duration=duration)])
                continue
            if action == "volume":
                value = edits._number(step["gain"],"gain",0,10)
                work = edits.apply(work,[dict(op="gain",id=sid,db=0)])
                edits._find_segment(work,sid)[1]["volume"] = value
                continue
            if action == "timing" and "frames" not in step:
                raise ValueError("Missing frames")
            if "frames" in step:
                tr = seg["target_timerange"]
                if action=="replace":
                    edits._transition_guard(track,seg,mats)
                    before = edits._overlaps(work)
                    seg["target_timerange"] = dict(start=first,duration=last-first)
                    track["segments"].sort(key=lambda s:s["target_timerange"]["start"])
                    if any(v > before.get(k,0)+2 for k,v in edits._overlaps(work).items()):
                        raise ValueError("Replacement overlaps another segment")
                else:
                    pair = [round(us*fps/1000000) for us in (tr["start"],tr["start"]+tr["duration"])]
                    work = apply(work,dict(op="frame_timing",id=sid,old=old,old_frames=pair,
                                           fps=rate,frames=step["frames"]),root)
            if action == "subtitle":
                if "preset_dir" in step and "rise_ms" not in step:
                    raise ValueError("preset_dir requires rise_ms")
                ops = [dict(op="replace_text",id=sid,old=old,text=step["text"])]
                if "rise_ms" in step:
                    if type(step["rise_ms"]) is not int or step["rise_ms"]<=0:
                        raise ValueError("Expected positive integral rise_ms")
                    if "preset_dir" in step:
                        directory = step["preset_dir"]
                    else:
                        import os
                        if "LOCALAPPDATA" not in os.environ:
                            raise ValueError("Supply preset_dir for this machine")
                        cache = Path(os.environ["LOCALAPPDATA"])/"JianyingPro"/"User Data"/"Cache"
                        paths = [f.parent for f in cache.glob("*/6763470111253729803/*/anim.prefab")
                                 if (f.parent/"config.json").is_file()]
                        if len(paths)!=1:
                            raise ValueError("Select one local slide-up preset using preset_dir")
                        directory = str(paths[0])
                    ops.append(dict(op="slide_up",id=sid,old=step["text"],
                                    duration=step["rise_ms"]/1000,preset_dir=directory))
                work = edits.apply(work,ops)
            if action == "replace":
                if not Path(step["path"]).is_absolute():
                    raise ValueError("Use an absolute replacement path")
                interval = step.get("source_us")
                if "source_us" in step and (not isinstance(interval,list) or len(interval)!=2 or
                        any(type(n) is not int for n in interval) or interval[0]<0 or interval[1]<=0):
                    raise ValueError("Expected source_us [start, duration]")
                op = {"op":"replace_media","id":sid,"old":old,"path":step["path"],
                      "in":interval[0]/1e6 if interval else 0}
                work = native_ops.apply(work,op,root)
                changed = edits._find_segment(work,sid)[1]
                new = edits._materials(work)[changed["material_id"]][1]
                length = interval[1] if interval else new["duration"]
                if ((interval and sum(interval)>new["duration"]) or
                        abs(length-changed["target_timerange"]["duration"])>1+500000/fps):
                    raise ValueError("Source duration differs by more than half a frame or exceeds media")
        except (ValueError,KeyError,TypeError,IndexError) as e:
            raise ValueError(f"edits[{i}]: {e}") from e
    draft.check(work)
    return work
