"""Build and extend editable timelines using local media."""

import copy
import math
import re
import uuid
from pathlib import Path

import draft


_COMMON = "path (local file), track (name), start (target seconds), in (source seconds), duration (target seconds)"
OPS = {
    "add_video": f"{_COMMON}, speed (0.1–10), volume (linear 0–10), transition (enum name), transition_duration (seconds).",
    "add_audio": f"{_COMMON}, speed (0.1–10), volume (linear 0–10).",
    "add_image": f"{_COMMON}; in must be 0 and duration defaults to 3 seconds. Optional transition and transition_duration.",
}
_COMMON_FIELDS = {"op", "path", "track", "start", "in", "duration"}
_VIDEO_SUFFIXES = {".mp4", ".mov", ".avi", ".mkv", ".m4v", ".webm", ".mpg", ".mpeg", ".mts"}
_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
_AUDIO_SUFFIXES = {".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".wma", ".aiff"}


def _number(value, field, lower, upper):
    if type(value) not in (float, int) or not lower <= value <= upper:
        raise ValueError(f"{field} must be a finite number between {lower} and {upper}")
    return value


def _time(value, field):
    return round(_number(value, field, 0, 7 * 24 * 3600) * 1_000_000)


def _local_path(value, root, suffixes):
    if not isinstance(value, str) or not value or "\x00" in value:
        raise ValueError("path must be a local media path")
    normalized = value.replace("\\", "/")
    if (normalized.startswith("//") or "://" in normalized
            or ":" in re.sub(r"^[a-zA-Z]:/", "", normalized)):
        raise ValueError("Remote paths and device paths are unsupported")
    path = Path(normalized)
    if ((path.drive or path.anchor) and not path.is_absolute()) or ".." in path.parts:
        raise ValueError("Use an absolute path or a path within the source root")
    root = Path(root).resolve()
    full = (root / path).resolve()
    if not path.is_absolute() and not full.is_relative_to(root):
        raise ValueError("Relative media path resolves outside source root")
    if full.suffix.lower() not in suffixes or not full.is_file():
        raise ValueError("Expected a supported, existing local media file")
    return full


def _is_track_kind(track, kind, videos):
    return track["type"] == kind or (
        track["type"] == "mixed" and kind == "video" and track["segments"]
        and all(seg["material_id"] in videos for seg in track["segments"])
    )


def _matching_track(doc, name, kind, explicit):
    tracks = [track for track in doc["tracks"] if track.get("name") == name]
    if len(tracks) > 1:
        raise ValueError("Multiple tracks share this name. Choose a unique track name.")
    videos = {m["id"] for m in doc["materials"].get("videos", [])
              if m.get("type") in ("video", "photo")}
    if not tracks:
        if not explicit and kind == "video":
            return next((t for t in doc["tracks"] if _is_track_kind(t, kind, videos)), None)
        return None
    track = tracks[0]
    if _is_track_kind(track, kind, videos):
        return track
    raise ValueError("Named track has an incompatible type")


def _end(segment):
    target = segment["target_timerange"]
    return target["start"] + target["duration"]


def _build_clip(j, operation, target_start, path):
    op = operation["op"]
    audio, image = op == "add_audio", op == "add_image"
    material_cls = j.AudioMaterial if audio else j.VideoMaterial
    material = material_cls(str(path))
    if not audio and material.material_type != ("photo" if image else "video"):
        raise ValueError("Media content does not match requested operation")
    source_start = _time(operation.get("in", 0), "in")
    if image and source_start:
        raise ValueError("Still images require in=0")
    speed = _number(operation.get("speed", 1), "speed", .1, 10)
    volume = _number(operation.get("volume", 1), "volume", 0, 10)
    remaining = int(material.duration) - source_start
    if "duration" in operation:
        duration = _time(operation["duration"], "duration")
    else:
        duration = 3_000_000 if image else math.floor(remaining / speed)
    source_duration = round(duration * speed)
    if min(duration, source_duration) <= 0 or source_duration > remaining:
        raise ValueError("Selected source range exceeds media duration or is empty")
    segment_cls = j.AudioSegment if audio else j.VideoSegment
    # With both timeranges supplied, the library derives the effective speed.
    # This keeps the requested target duration exact after rounding to microseconds.
    clip = segment_cls(material, j.Timerange(target_start, duration), volume=volume,
                       source_timerange=j.Timerange(source_start, source_duration))
    if "transition" in operation:
        name = operation["transition"]
        if not isinstance(name, str) or name not in j.TransitionType.__members__:
            raise ValueError("Unknown transition. Use a pyJianYingDraft TransitionType member name.")
        length = _time(operation.get("transition_duration", .25), "transition_duration")
        if not 0 < length <= duration:
            raise ValueError("Transition duration must fit within this clip")
        clip.add_transition(j.TransitionType[name], duration=length)
    return clip, duration


def insert(doc: dict, operation: dict, root: Path) -> dict:
    """Insert one clip without modifying the original timeline or media."""
    import pyJianYingDraft as j

    if not isinstance(operation, dict) or not isinstance(operation.get("op"), str) or operation["op"] not in OPS:
        raise ValueError("Expected a supported add_video, add_audio or add_image operation")
    op = operation["op"]
    audio, image = op == "add_audio", op == "add_image"
    allowed = set(_COMMON_FIELDS)
    if not image:
        allowed.update(("speed", "volume"))
    if not audio:
        allowed.update(("transition", "transition_duration"))
    extra = operation.keys() - allowed
    if extra:
        raise ValueError(f"Unsupported {op} fields: {', '.join(sorted(map(str, extra)))}")
    if "transition_duration" in operation and "transition" not in operation:
        raise ValueError("transition_duration requires transition")
    track_name = operation.get("track", "Audio" if audio else "Video")
    if not isinstance(track_name, str) or not track_name.strip():
        raise ValueError("track must be a nonempty name")
    kind = "audio" if audio else "video"
    path = _local_path(operation.get("path"), root, _AUDIO_SUFFIXES if audio else
                       _IMAGE_SUFFIXES if image else _VIDEO_SUFFIXES)

    result = copy.deepcopy(doc)
    track = _matching_track(result, track_name, kind, explicit="track" in operation)
    segments = track["segments"] if track else []
    start = (_time(operation["start"], "start") if "start" in operation else
             max((_end(segment) for segment in segments), default=0))
    clip, duration = _build_clip(j, operation, start, path)
    end = start + duration
    if any(start < _end(s) and s["target_timerange"]["start"] < end for s in segments):
        raise ValueError("Inserted clip overlaps an existing clip on the same track")
    result["duration"] = max(result["duration"], end)

    # Build references using the same library path as any other new layer.
    if track is None:
        first_visual = not audio and not any(t["type"] != "audio" for t in result["tracks"])
        draft.append_layer(result, kind, track_name, [clip], render_index=0 if first_visual else None)
    else:
        index = next(i for i, t in enumerate(result["tracks"]) if t is track)
        render_index = track["segments"][0].get("render_index", 0) if segments else 0
        draft.append_layer(result, kind, uuid.uuid4().hex, [clip], render_index=render_index)
        segment, = result["tracks"].pop()["segments"]
        track = result["tracks"][index]
        existing = track["segments"]
        segment["track_render_index"] = existing[0].get("track_render_index", index) if existing else index
        existing.append(segment)
        existing.sort(key=lambda s: s["target_timerange"]["start"])
        draft.check(result)
    return result


def create(spec: dict, root: Path) -> dict:
    """Assemble a fresh timeline from a canvas and a sequence of insert operations."""
    import json
    import pyJianYingDraft as j

    if not isinstance(spec, dict) or set(spec) != {"width", "height", "fps", "clips"}:
        raise ValueError("Expected width, height, fps and clips")
    for field, lower, upper in (("width", 1, 16384), ("height", 1, 16384), ("fps", 1, 240)):
        if type(spec[field]) is not int or not lower <= spec[field] <= upper:
            raise ValueError(f"{field} must be an integer between {lower} and {upper}")
    if not isinstance(spec["clips"], list) or not spec["clips"]:
        raise ValueError("clips must be a nonempty list")
    doc = json.loads(j.ScriptFile(spec["width"], spec["height"], spec["fps"], False).dumps())
    for operation in spec["clips"]:
        doc = insert(doc, operation, root)
    draft.check(doc)
    return doc
