"""Add locally available native styles to a copy of a readable timeline."""
import copy
import math
from pathlib import Path
import uuid

import draft

OPS = {
    "filter": "id, name, resource_path, optional intensity (0..100), or explicitly allow_uncached=true without resource_path.",
    "video_effect": "id, name, resource_path, or explicitly allow_uncached=true without resource_path.",
    "transition": "id (outgoing video), name, duration (seconds), resource_path or explicitly allow_uncached=true.",
    "text_animation": "id, name, phase (in/out/loop), duration, resource_path or explicitly allow_uncached=true.",
    "flower": "id, name (exact local catalogue entry), resource_path or explicitly allow_uncached=true.",
}


def _pick(enum, name):
    if not isinstance(name, str) or not name:
        raise ValueError("name must be a nonempty exact resource name")
    matches = [e for e in enum if name in (e.name, getattr(e.value, "name", None), getattr(e.value, "title", None))]
    if len(matches) != 1 or getattr(matches[0].value, "is_vip", None) is not False:
        raise ValueError("Expected exactly one free native resource with that name")
    return matches[0]


def _asset(path, ids, allow_uncached=False):
    if type(allow_uncached) is not bool:
        raise ValueError("allow_uncached must be a boolean")
    if path is None and allow_uncached:
        return None
    if not isinstance(path, str):
        raise ValueError("resource_path must be a local absolute path")
    p = Path(path)
    if path.replace(chr(92),"/").startswith("//") or not p.is_absolute() or not p.exists() or not ({str(i) for i in ids if i} & set(p.parts)):
        raise ValueError("resource_path must exist and contain the chosen resource ID as a path component")
    if p.is_dir() and not any(x.is_file() and x.stat().st_size > 0 for x in p.rglob("*")):
        raise ValueError("Resource directory is empty")
    if p.is_file() and not p.stat().st_size:
        raise ValueError("Resource file is empty")
    return str(p)


def _duration(value, limit):
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        raise ValueError("duration must be positive finite seconds")
    us = round(value * 1e6)
    if not 0 < us <= limit:
        raise ValueError("duration exceeds clip length")
    return us


def _find(doc, sid):
    matches = [(t, s) for t in doc["tracks"] for s in t["segments"] if s.get("id") == sid]
    if len(matches) != 1:
        raise ValueError("Need a unique top-level segment ID")
    materials = {m["id"]: (kind, m) for kind, items in doc["materials"].items() if isinstance(items, list)
                 for m in items if isinstance(m, dict) and m.get("id")}
    track, seg = matches[0]
    group, material = materials[seg["material_id"]]
    refs = seg.setdefault("extra_material_refs", [])
    if not isinstance(refs, list) or any(ref not in materials for ref in refs):
        raise ValueError("Invalid segment references")
    return track, seg, group, material, materials


def _attach(doc, seg, group, item):
    doc["materials"].setdefault(group, []).append(item)
    seg["extra_material_refs"].append(item["id"])


def apply(doc, op, root=None):
    """Return an edited independent document. root is reserved for caller compatibility."""
    import pyJianYingDraft as j
    from pyJianYingDraft.video_segment import Filter, VideoEffect, Transition
    from pyJianYingDraft.animation import Text_animation
    from pyJianYingDraft.text_segment import TextEffect

    if not isinstance(op, dict):
        raise ValueError("Expected an operation object")
    kind = op.get("op")
    fields = {
        "filter": ({"op", "id", "name"}, {"intensity", "resource_path", "allow_uncached"}),
        "video_effect": ({"op", "id", "name"}, {"resource_path", "allow_uncached"}),
        "transition": ({"op", "id", "name", "duration"}, {"resource_path", "allow_uncached"}),
        "text_animation": ({"op", "id", "name", "phase", "duration"}, {"resource_path", "allow_uncached"}),
        "flower": ({"op", "id", "name"}, {"resource_path", "allow_uncached"}),
    }
    if kind not in fields or not fields[kind][0] <= op.keys() or op.keys() - fields[kind][0] - fields[kind][1]:
        raise ValueError("Unknown styling operation or unsupported fields")
    if not isinstance(op["id"], str) or not op["id"] or not isinstance(op["name"], str) or not op["name"]:
        raise ValueError("id and name must be nonempty strings")
    draft.check(doc)
    out = copy.deepcopy(doc)
    track, seg, group, material, materials = _find(out, op["id"])
    def get_asset(ids):
        return _asset(op.get("resource_path"), ids, op.get("allow_uncached", False))
    if kind in ("filter", "video_effect", "transition"):
        if group != "videos" or material.get("type") not in ("video", "photo"):
            raise ValueError("Expected a plain video or image segment")
        if any(materials[r][0] == "drafts" for r in seg["extra_material_refs"]):
            raise ValueError("Edit inside composite explicitly")
    else:
        if group != "texts":
            raise ValueError("Expected an editable text segment")
    if kind == "filter":
        choice = _pick(j.FilterType, op["name"])
        intensity = op.get("intensity", 100)
        if type(intensity) not in (int, float) or not math.isfinite(intensity) or not 0 <= intensity <= 100:
            raise ValueError("intensity must be 0..100")
        path = get_asset((choice.value.effect_id, choice.value.resource_id))
        item = Filter(choice.value, intensity / 100).export_json()
        if path: item["path"] = path
        _attach(out, seg, "filters", item)
    elif kind == "video_effect":
        choice = _pick(j.VideoSceneEffectType, op["name"])
        path = get_asset((choice.value.effect_id, choice.value.resource_id))
        item = VideoEffect(choice).export_json()
        if path: item["path"] = path
        _attach(out, seg, "video_effects", item)
    elif kind == "transition":
        choice = _pick(j.TransitionType, op["name"])
        if any(materials[r][0] == "transitions" for r in seg["extra_material_refs"]):
            raise ValueError("Outgoing segment already has a transition")
        end = seg["target_timerange"]["start"] + seg["target_timerange"]["duration"]
        adjacent = [s for s in track["segments"] if s["id"] != seg["id"] and abs(s["target_timerange"]["start"] - end) <= 2]
        if len(adjacent) != 1 or materials[adjacent[0]["material_id"]][0] != "videos":
            raise ValueError("Transition requires one directly adjacent next video")
        limit = min(seg["target_timerange"]["duration"], adjacent[0]["target_timerange"]["duration"])
        length = _duration(op["duration"], limit)
        path = get_asset((choice.value.effect_id, choice.value.resource_id))
        item = Transition(choice, length).export_json()
        if path: item["path"] = path
        _attach(out, seg, "transitions", item)
    elif kind == "text_animation":
        phase = op["phase"]
        enum = {"in": j.TextIntro, "out": j.TextOutro, "loop": j.TextLoopAnim}.get(phase)
        if enum is None or seg.get("common_keyframes") or seg.get("keyframe_refs"):
            raise ValueError("Choose in/out/loop on text without keyframes")
        choice = _pick(enum, op["name"])
        length = _duration(op["duration"], seg["target_timerange"]["duration"])
        path = get_asset((choice.value.effect_id, choice.value.resource_id))
        if path:
            p = Path(path)
            if not p.is_dir() or not (p / "config.json").is_file() or not (p / "anim.prefab").is_file():
                raise ValueError("Text animation requires a cached directory with config.json and anim.prefab")
        attached = [materials[r][1] for r in seg["extra_material_refs"] if materials[r][0] == "material_animations"]
        if len(attached) > 1:
            raise ValueError("Ambiguous existing text animation slots")
        slot = copy.deepcopy(attached[0]) if attached else dict(type="sticker_animation", multi_language_current="none", animations=[])
        if not isinstance(slot.get("animations"), list) or any(a.get("type") == phase for a in slot["animations"]):
            raise ValueError("Text already has this animation phase")
        slot["id"] = uuid.uuid4().hex
        start = seg["target_timerange"]["duration"] - length if phase == "out" else 0
        for existing in slot["animations"]:
            if phase in ("in", "out") and existing.get("type") in ("in", "out"):
                other_start = existing.get("start")
                other_duration = existing.get("duration")
                if (type(other_start) is not int or type(other_duration) is not int
                        or other_start < 0 or other_duration <= 0
                        or max(start, other_start) < min(start + length, other_start + other_duration)):
                    raise ValueError("Text entrance and exit animations overlap or have invalid timing")
        animation = Text_animation(choice, start, length).export_json()
        if path: animation["path"] = path
        slot["animations"].append(animation)
        if attached:
            seg["extra_material_refs"].remove(attached[0]["id"])
        _attach(out, seg, "material_animations", slot)
    else:
        import catalog
        record = catalog.exact("flower", op["name"])
        if record.get("vip") is not False:
            raise ValueError("Flower style must be marked free")
        effect_id, resource_id = record["effect_id"], record["resource_id"]
        path = get_asset((effect_id, resource_id))
        if any(materials[r][0] == "filters" and materials[r][1].get("type") == "text_effect" for r in seg["extra_material_refs"]):
            raise ValueError("Text already has a flower effect")
        item = TextEffect(effect_id, resource_id).export_json()
        if path: item["path"] = path
        _attach(out, seg, "filters", item)
    draft.check(out)
    return out
