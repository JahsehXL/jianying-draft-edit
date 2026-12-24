"""Apply ordered, declarative edits to a readable Jianying timeline."""
import copy
import json
import math
import uuid

import draft


OPS = {
    "transform": "id, optional scale (>0, absolute uniform multiplier), x, y (normalized Jianying coordinates, y up), rotation (degrees), opacity (0–1).",
    "gain": "id, db (relative dB change; silent clips remain silent).",
    "move": "id, start (target timeline seconds, same track, no ripple).",
    "trim": "id, start (seconds relative to current clip), duration (seconds to keep). Keeps the clip's target start. Plain forward 1x media and static text.",
    "zoom": "id, points ([[clip-relative seconds, multiplier], ...], ascending within a plain forward 1x video segment).",
    "replace_text": "id, text (plain text). Preserves one full-span style. Word timing and multiple rich-text spans need manual editing.",
    "add_text": "text, start, duration (timeline seconds), optional size (Jianying font size, default 8), x, y (normalized coordinates, defaults 0 and -0.65), track (new unique track name).",
    "remove": "id. Removes one segment instance without ripple. Keeps shared materials and track.",
}

FIELDS = {
    "transform": (set(), {"scale", "x", "y", "rotation", "opacity"}),
    "gain": ({"db"}, set()),
    "move": ({"start"}, set()),
    "trim": ({"start", "duration"}, set()),
    "zoom": ({"points"}, set()),
    "replace_text": ({"text"}, set()),
    "add_text": ({"text", "start", "duration"}, {"size", "x", "y", "track"}),
    "remove": (set(), set()),
}


def _number(value, label, low=None, high=None):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"{label} must be a finite number")
    if (low is not None and value < low) or (high is not None and value > high):
        raise ValueError(f"{label} is outside the supported range")
    return value


def _us(value, label):
    return round(_number(value, label, 0, 1e7) * 1e6)


def _text(value, label="text"):
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ValueError(f"{label} must be a nonempty string")
    return value


def _find_segment(doc, sid):
    matches = [(track, seg) for track in doc["tracks"]
               for seg in track["segments"] if seg.get("id") == sid]
    if len(matches) != 1:
        raise ValueError(f"Need a unique top-level segment ID: {sid}")
    return matches[0]


def _materials(doc):
    return {mat["id"]: (group, mat) for group, materials in doc["materials"].items()
            if isinstance(materials, list) for mat in materials
            if isinstance(mat, dict) and mat.get("id")}


def _animated(seg):
    return bool(seg.get("common_keyframes") or seg.get("keyframe_refs"))


def _transition_guard(track, seg, materials):
    def transition(candidate):
        return any(materials[ref][0] == "transitions" for ref in candidate.get("extra_material_refs", []))

    start = seg["target_timerange"]["start"]
    previous = [candidate for candidate in track["segments"]
                if candidate["target_timerange"]["start"] < start]
    previous = max(previous, default=None, key=lambda item: item["target_timerange"]["start"])
    if transition(seg) or (previous is not None and transition(previous)):
        raise ValueError("Edit the adjacent transition and its clip timing together")


def _transform(seg, group, fields):
    clip = seg.get("clip")
    if group == "audios" or not clip or not fields or _animated(seg):
        raise ValueError("Transform needs an unanimated visual clip and at least one value")
    if "scale" in fields:
        scale = _number(fields["scale"], "scale", 0.001, 100)
        if not seg.get("uniform_scale", {}).get("on", True):
            raise ValueError("Independent scale axes require a project-specific edit")
        clip["scale"] = {"x": scale, "y": scale}
    for axis in ("x", "y"):
        if axis in fields:
            clip.setdefault("transform", {"x": 0.0, "y": 0.0})[axis] = _number(fields[axis], axis, -100, 100)
    if "rotation" in fields:
        clip["rotation"] = _number(fields["rotation"], "rotation")
    if "opacity" in fields:
        clip["alpha"] = _number(fields["opacity"], "opacity", 0, 1)


def _gain(seg, group, mat, fields, materials):
    if (group not in ("audios", "videos") or mat.get("type") == "photo"
            or not mat.get("path") or any("volume" in c.get("property_type", "").lower()
                                          for c in seg.get("common_keyframes", []))
            or seg.get("keyframe_refs") or "volume" not in seg):
        raise ValueError("Gain needs a local media segment with a static volume")
    if any(materials[ref][0] == "drafts" for ref in seg.get("extra_material_refs", [])):
        raise ValueError("Adjust the relevant audio layer inside the composite")
    db = _number(fields["db"], "db", -100, 100)
    existing = _number(seg["volume"], "clip volume", 0)
    seg["volume"] = _number(existing * 10**(db/20), "resulting volume", 0, 10)


def _trim(seg, group, mat, fields, materials):
    if _animated(seg) or seg.get("reverse") or seg.get("speed", 1) != 1:
        raise ValueError("Trim needs forward 1x timing with no keyframes")
    for ref in seg.get("extra_material_refs", []):
        kind, material = materials[ref]
        plain_speed = kind == "speeds" and material.get("speed", 1) == 1 and not material.get("curve_speed")
        if not plain_speed:
            raise ValueError(f"Trim with linked {kind} requires a project-specific edit")
    target = seg["target_timerange"]
    offset = _us(fields["start"], "start")
    length = _us(fields["duration"], "duration")
    if length <= 0 or offset + length > target["duration"]:
        raise ValueError("Trim must keep a nonempty interval within the original clip")
    source = seg.get("source_timerange")
    if group == "texts":
        if mat.get("type") == "subtitle" or _has_word_timing(mat):
            raise ValueError("Timed subtitles require a project-specific trim")
    elif group in ("audios", "videos") and mat.get("path") and source:
        if abs(source["duration"] - target["duration"]) > 2:
            raise ValueError("Source and target time mapping differs")
        new_start = source["start"] + offset
        limit = mat.get("duration", 0)
        if new_start < 0 or (limit > 0 and mat.get("type") != "photo"
                             and new_start + length > limit + 2):
            raise ValueError("Trim exceeds source duration")
        source.update(start=new_start, duration=length)
    else:
        raise ValueError("Unsupported source mapping for trim")
    target["duration"] = length


def _has_word_timing(mat):
    for key in ("words", "current_words", "word_infos", "word_timestamps", "word_indices", "word_times"):
        value = mat.get(key)
        if isinstance(value, dict):
            if any(value.values()):
                return True
        elif value:
            return True
    return False


def _replace_text(doc, seg, group, mat, value):
    text = _text(value)
    if group != "texts" or _has_word_timing(mat):
        raise ValueError("Replacement needs a text material without word timing")
    payload = json.loads(mat["content"])
    old = payload["text"]
    if text == old:
        return
    styles = payload["styles"]
    units = lambda s: len(s.encode("utf-16-le")) // 2
    if (len(styles) != 1 or styles[0].get("range") not in ([0, len(old)], [0, units(old)])
            or _has_word_timing(payload)):
        raise ValueError("Text with multiple or partial spans needs a project-specific edit")
    # Preserve the demonstrated range convention when astral characters distinguish it.
    end = styles[0]["range"][1]
    if len(text) != units(text) and len(old) == units(old):
        raise ValueError("Cannot infer the source style's Unicode range convention")
    styles[0]["range"][1] = units(text) if end != len(old) else len(text)
    payload["text"] = text
    new = copy.deepcopy(mat)
    new["id"] = uuid.uuid4().hex
    new["content"] = json.dumps(payload, ensure_ascii=False)
    for key in ("text", "recognize_text"):
        if mat.get(key) == old:
            new[key] = text
    doc["materials"][group].append(new)
    seg["material_id"] = new["id"]


def _add_text(doc, fields):
    import pyJianYingDraft as j

    name = _text(fields["track"], "track") if "track" in fields else "Title " + uuid.uuid4().hex[:8]
    style = j.TextStyle(size=_number(fields.get("size", 8), "size", 0.1, 300), align=1)
    settings = j.ClipSettings(transform_x=_number(fields.get("x", 0), "x", -100, 100),
                              transform_y=_number(fields.get("y", -.65), "y", -100, 100))
    start = _us(fields["start"], "start")
    duration = _us(fields["duration"], "duration")
    if duration <= 0:
        raise ValueError("Text duration must exceed zero")
    clip = j.TextSegment(_text(fields["text"]), j.Timerange(start, duration),
                         style=style, clip_settings=settings)
    draft.append_layer(doc, "text", name, [clip])


def _edit(doc, op, fields):
    if op == "add_text":
        _add_text(doc, fields)
        return
    track, seg = _find_segment(doc, _text(fields.pop("id"), "id"))
    materials = _materials(doc)
    group, mat = materials[seg["material_id"]]
    if op in {"move", "trim", "remove"}:
        _transition_guard(track, seg, materials)
    if op == "transform":
        _transform(seg, group, fields)
    elif op == "gain":
        _gain(seg, group, mat, fields, materials)
    elif op == "move":
        seg["target_timerange"]["start"] = _us(fields["start"], "start")
        _transition_guard(track, seg, materials)
        track["segments"].sort(key=lambda clip: clip["target_timerange"]["start"])
    elif op == "trim":
        _trim(seg, group, mat, fields, materials)
    elif op == "zoom":
        if group != "videos" or not mat.get("path") or mat.get("type") != "video" or _animated(seg):
            raise ValueError("Zoom needs an unanimated video segment")
        pairs = fields["points"]
        if not isinstance(pairs, list) or any(not isinstance(p, list) or len(p) != 2 for p in pairs):
            raise ValueError("points must be an array of [seconds, multiplier] arrays")
        draft.add_zoom(seg, [(_us(t, "point time"), _number(z, "multiplier", .001, 100)) for t, z in pairs])
    elif op == "replace_text":
        _replace_text(doc, seg, group, mat, fields["text"])
    elif op == "remove":
        track["segments"].remove(seg)


def _overlaps(doc):
    result = {}
    for index, track in enumerate(doc["tracks"]):
        clips = sorted(track["segments"], key=lambda s: s["target_timerange"]["start"])
        for i, left in enumerate(clips):
            a = left["target_timerange"]
            end = a["start"] + a["duration"]
            for j in range(i+1, len(clips)):
                right = clips[j]
                b = right["target_timerange"]
                if b["start"] >= end - 2:
                    break
                overlap = min(end, b["start"] + b["duration"]) - b["start"]
                if overlap > 2:
                    result[(index, *sorted((left["id"], right["id"])))] = overlap
    return result


def apply(doc, operations, *, start_index=None):
    """Return an edited copy, validating conflicts after the ordered batch."""
    try:
        draft.check(doc)
        if not isinstance(operations, list):
            raise ValueError("Expected an operations array")
        ids = [seg["id"] for seg in draft.segments(doc)]
        if len(ids) != len(set(ids)):
            raise ValueError("Top-level segment IDs must be unique")
        before = _overlaps(doc)
        new = copy.deepcopy(doc)
        for i, item in enumerate(operations, 1):
            try:
                op = item.get("op") if isinstance(item, dict) else None
                if not isinstance(op, str) or op not in FIELDS:
                    raise ValueError("Unknown edit operation")
                required, optional = FIELDS[op]
                required = required | ({"id"} if op != "add_text" else set())
                fields = {k: v for k, v in item.items() if k != "op"}
                missing = required - fields.keys()
                extra = fields.keys() - required - optional
                if missing or extra:
                    raise ValueError(f"missing fields {sorted(missing)}, unsupported fields {sorted(extra)}")
                _edit(new, op, fields)
            except (KeyError, IndexError, AttributeError, ValueError, TypeError, OverflowError, ImportError) as exc:
                prefix = f"Operation {i} ({op})" if start_index is None else f"operations[{start_index + i - 1}] ({op})"
                raise ValueError(f"{prefix}: {exc}") from exc
        for key, offset in _overlaps(new).items():
            if offset > before.get(key, 0) + 2:
                _, a, b = key
                raise ValueError(f"New or enlarged same-track overlap: {a}, {b}")
        draft.check(new)
        return new
    except (KeyError, IndexError, AttributeError, TypeError, OverflowError) as exc:
        raise ValueError(f"Unsupported timeline structure: {exc}") from exc
