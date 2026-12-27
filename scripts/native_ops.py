"""Local resource lookup, guarded replacement and native camera/mask keyframes."""
import copy
import math
import uuid
from pathlib import Path

import assemble
import draft
import edits

OPS = {
    "replace_media": "id, old (exact filename), path, optional in (source seconds). Keeps the timeline and creates an independent material.",
    "focus": "id, points [[seconds,relative_scale,x,y],...]. Full-frame compound only. x,y are absolute Jianying shifts, y up. Optional easing: smooth or linear.",
    "rectangle": "id, points [[seconds,centerX,centerY,width,height,rotation,feather],...]. Native rectangle. Optional template (timeline JSON), easing (linear or smooth).",
}

def _replace(doc, seg, group, mat, op, root):
    import pyJianYingDraft as j
    old = Path(mat.get("path", "")).name
    if not old or old != op.get("old") or op.keys() - {"op", "id", "path", "old", "in"}:
        raise ValueError("Check old filename and replacement fields")
    if (group not in ("videos", "audios") or mat.get("type") not in
            ("video", "photo", "music", "audio", "extract_music") or edits._animated(seg)
            or mat.get("production_path") or seg.get("reverse") or seg.get("is_reverse") or seg.get("speed", 1) != 1):
        raise ValueError("Expected an unanimated local clip at 1x without processed media")
    audio, photo = group == "audios", mat.get("type") == "photo"
    suffixes = (assemble._AUDIO_SUFFIXES | {'.mp4'}) if audio else assemble._IMAGE_SUFFIXES if photo else assemble._VIDEO_SUFFIXES
    path = assemble._local_path(op["path"], root, suffixes)
    new = (j.AudioMaterial if audio else j.VideoMaterial)(str(path)).export_json()
    if not audio and new["type"] != mat["type"]:
        raise ValueError("Replacement has different media type")
    start = assemble._time(op.get("in", 0), "in")
    duration = seg["target_timerange"]["duration"]
    new.update(type=mat["type"], local_material_id=str(uuid.uuid4()))
    if not photo:
        import media_sync
        details = media_sync.verify(mat, new, start, duration, root)
        new["duration"] = details["duration_us"]
    if photo and start:
        raise ValueError("Replacement cannot cover source range")
    for field in ("crop", "crop_ratio", "crop_scale"):
        if field in mat:
            new[field] = copy.deepcopy(mat[field])
    doc["materials"][group].append(new)
    seg["material_id"] = new["id"]
    seg["source_timerange"] = dict(start=start, duration=duration)


def _samples(op, seg, count, fps):
    points = op["points"]
    easing = op.get("easing", "smooth")
    if (easing not in ("smooth", "linear") or not isinstance(points, list)
            or not 2 <= len(points) <= 10000 or not 0 < fps <= 240):
        raise ValueError("Expected 2..10000 points and linear or smooth easing")
    prev = None
    total = 0
    for point in points:
        if (not isinstance(point, list) or len(point) != count or
                any(type(v) not in (int, float) or not math.isfinite(v) for v in point)):
            raise ValueError("Invalid keyframe point")
        t = assemble._time(point[0], "time")
        if t >= seg["target_timerange"]["duration"] or prev is not None and t <= last:
            raise ValueError("Times must increase within the clip")
        if prev is not None and easing == "smooth" and prev != point[1:]:
            steps = max(1, round((t-last)*fps/1e6))
            total += steps-1
            if total > 10000:
                raise ValueError("Split long movements into shorter clips")
            for i in range(1, steps):
                u = i/steps
                w = u*u*(3-2*u)
                yield last + round(u*(t-last)), [a+(b-a)*w for a,b in zip(prev,point[1:])]
        yield t, point[1:]
        prev, last = point[1:], t
        total += 1


def _curves(seg, names, samples, material_id=""):
    from pyJianYingDraft.keyframe import Keyframe
    offset = (seg.get("source_timerange") or {}).get("start", 0)
    curves = []
    for i, name in enumerate(names):
        keys = [Keyframe(offset+t, round(values[i], 9)).export_json() for t, values in samples]
        curves.append(dict(id=str(uuid.uuid4()).upper(), property_type=name,
                           material_id=material_id, keyframe_list=keys))
    seg.setdefault("common_keyframes", []).extend(curves)


def _focus(doc, seg, refs, samples):
    children = [a for a in draft.entries(doc) if a["id"] in refs]
    clip = seg["clip"]
    if (len(children) != 1 or not seg.get("uniform_scale", {}).get("on", True)
            or clip.get("rotation", 0) or any(clip["scale"][k] != 1 or
                clip["transform"][k] != 0 for k in "xy")):
        raise ValueError("Select a centred compound at 100% without rotation")
    canvas = doc["canvas_config"]
    child = children[0]["draft"]["canvas_config"]
    if canvas["width"]*child["height"] != canvas["height"]*child["width"]:
        raise ValueError("Compound and parent aspect ratios differ")
    for _, (z,x,y) in samples:
        if not 1 <= z <= 5 or max(abs(x),abs(y)) > z-1+1e-9:
            raise ValueError("Scale/position would uncover the canvas")
    _curves(seg, ["KFTypeScaleX", "KFTypePositionX", "KFTypePositionY"], samples)


def _absolute_local(value):
    if not isinstance(value, str) or value.replace(chr(92), "/").startswith("//") or not Path(value).is_absolute():
        raise ValueError("Supply an absolute local path")
    return Path(value)


def _rectangle(doc, seg, refs, samples, template):
    mats = doc["materials"]
    masks = [m for m in mats.get("common_mask", []) if m["id"] in refs]
    if any(m["id"] in refs for m in mats.get("masks", [])):
        raise ValueError("Legacy mask present")
    if template is not None:
        if masks:
            raise ValueError("A mask is already attached")
        data = draft.read(_absolute_local(template))
        src = data["materials"]["common_mask"] if "materials" in data else [data]
        masks = [copy.deepcopy(m) for m in src if m.get("resource_type") == "rectangle"]
        if len(masks) != 1:
            raise ValueError("Template needs exactly one native rectangle")
        masks[0].update(id=str(uuid.uuid4()).upper(), constant_material_id=str(uuid.uuid4()).upper())
        mats.setdefault("common_mask", []).append(masks[0])
        seg.setdefault("extra_material_refs", []).append(masks[0]["id"])
    if len(masks) != 1 or masks[0].get("resource_type") != "rectangle":
        raise ValueError("Select a single native common_mask rectangle")
    mask = masks[0]
    if (mask.get("type") != "mask" or not mask.get("resource_id")
            or not _absolute_local(mask.get("path")).is_dir() or mask.get("common_keyframes")):
        raise ValueError("Expected a locally available static rectangle preset")
    cid = mask.get("constant_material_id")
    if (not cid or list(draft.refs(doc)).count(mask["id"]) != 1 or
            sum(m.get("constant_material_id") == cid for m in mats["common_mask"]) != 1):
        raise ValueError("Missing or shared rectangle binding")
    for _, (x,y,w,h,angle,feather) in samples:
        if max(abs(x),abs(y)) > 1 or not 0 < min(w,h) <= max(w,h) <= 1 or not 0 <= feather <= 1:
            raise ValueError("Invalid normalized rectangle")
    fields = ("centerX", "centerY", "width", "height", "rotation", "feather")
    mask.setdefault("config", {}).update(zip(fields, samples[0][1]))
    axes = ("PositionX", "PositionY", "SizeWidth", "SizeHeight", "Rotation", "Feather")
    _curves(seg, ["KFTypeCommonMask"+axis for axis in axes], samples, cid)


def apply(doc, op, root):
    draft.check(doc)
    new = copy.deepcopy(doc)
    _, seg = edits._find_segment(new, op["id"])
    group, mat = edits._materials(new)[seg["material_id"]]
    if op["op"] == "replace_media":
        _replace(new, seg, group, mat, op, root)
    else:
        focus = op["op"] == "focus"
        if (op["op"] not in OPS or op.keys() - {"id","op","points","easing"} - (set() if focus else {"template"})
                or group != "videos" or seg.get("speed", 1) != 1 or seg.get("reverse") or edits._animated(seg)):
            raise ValueError("Check fields and select an unanimated 1x clip")
        samples = list(_samples(op, seg, 4 if focus else 7, new["fps"]))
        refs = seg.get("extra_material_refs", [])
        if focus:
            _focus(new, seg, refs, samples)
        else:
            _rectangle(new, seg, refs, samples, op.get("template"))
    draft.check(new)
    return new
