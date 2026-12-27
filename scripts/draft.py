"""Local Jianying timeline interchange. Python 3.10+. Build and editing helpers use pyJianYingDraft."""
import argparse
import copy
import json
import math
import re
import shutil
import tempfile
import time
import uuid
from pathlib import Path


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write(path, data):
    with Path(path).open("x", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def entries(doc):
    return doc.get("materials", {}).get("drafts", [])


def segments(doc):
    for track in doc.get("tracks", []):
        yield from track.get("segments", [])


def refs(doc):
    for seg in segments(doc):
        yield seg["material_id"]
        yield from seg.get("extra_material_refs", [])


def summary(doc):
    return dict(name=doc.get("name"), id=doc.get("id"), us=doc.get("duration"),
                tracks=[(t.get("type"), len(t.get("segments", []))) for t in doc.get("tracks", [])])


def inspect_project(root):
    if not root.is_dir():
        raise ValueError("Choose an existing draft directory")
    for f in [root/"draft_content.json", *sorted(root.glob("Timelines/*/draft_content.json")),
              *sorted(root.glob("subdraft/*/draft_content.json"))]:
        if not f.is_file():
            continue
        row = dict(file=str(f.relative_to(root)), modified=f.stat().st_mtime)
        try:
            w = read(f)
            row.update(summary(w))
            row["embedded"] = [dict(summary(a["draft"]), entry=a["id"],
                                    referenced=a["id"] in set(refs(w))) for a in entries(w)]
        except (ValueError, TypeError, KeyError, AttributeError):
            row["status"] = "unreadable or unsupported"
        print(json.dumps(row, ensure_ascii=False))


def extract(w, entry=None):
    if not entry:
        if not w.get("duration"):
            raise ValueError("Wrapper detected. Choose --entry using inspect")
        return copy.deepcopy(w)
    pool = {a["id"]: a for a in entries(w)}
    if entry not in pool or len(pool) != len(entries(w)):
        raise ValueError("Unknown or ambiguous entry")
    out = copy.deepcopy(pool[entry]["draft"])
    # Native wrappers may store sibling dependencies alongside the selected timeline.
    needed = set()
    def visit(doc):
        local = {e["id"] for e in entries(doc)}
        for ref in refs(doc):
            if ref == entry:
                raise ValueError("Circular reference")
            if ref in pool and ref not in local and ref not in needed:
                needed.add(ref)
                visit(pool[ref]["draft"])
        for e in entries(doc):
            visit(e["draft"])
    visit(out)
    if needed:
        out["materials"].setdefault("drafts", []).extend(copy.deepcopy(
            [e for e in entries(w) if e["id"] in needed]))
    return out


def check(doc):
    issues = []
    def walk(d, inherited, label):
        ids = [m["id"] for group in d["materials"].values() if isinstance(group, list)
               for m in group if isinstance(m, dict) and m.get("id")]
        if len(ids) != len(set(ids)):
            issues.append(f"{label}: duplicate material IDs")
        missing = set(refs(d)) - set(ids) - inherited
        if missing:
            issues.append(f"{label}: unresolved references {sorted(missing)}")
        if not d.get("duration", 0) > 0:
            issues.append(f"{label}: empty duration")
        if "fps" in d and (type(d["fps"]) not in (int, float) or not 0 < d["fps"] < math.inf):
            issues.append(f"{label}: invalid fps")
        seen = set()
        for s in segments(d):
            if not s.get("id") or s["id"] in seen:
                issues.append(f"{label}: missing or duplicate segment ID")
            seen.add(s.get("id"))
            vol = s.get("volume", 1)
            if type(vol) not in (int, float) or not 0 <= vol < math.inf:
                issues.append(f"{label}: invalid volume")
            t = s["target_timerange"]
            if t["start"] < 0 or t["duration"] <= 0 or t["start"]+t["duration"] > d["duration"]+2:
                issues.append(f"{label}: check target range {s.get('id')}")
            for curve in s.get("common_keyframes", []):
                prop = curve.get("property_type")
                if prop == "UNIFORM_SCALE":
                    issues.append(f"{label}: invalid UNIFORM_SCALE on {s.get('id')}, use KFTypeScaleX with uniform_scale.on")
                if prop in ("KFTypeScaleX", "KFTypeScaleY", "KFTypePositionX", "KFTypePositionY"):
                    for point in curve["keyframe_list"]:
                        values = point.get("values")
                        if (not isinstance(values, list) or len(values) != 1
                                or type(values[0]) not in (int, float) or not math.isfinite(values[0])
                                or ("Scale" in prop and values[0] <= 0)):
                            issues.append(f"{label}: invalid {prop} on {s.get('id')}")
                            break
                times = [u.get("time_offset", 0) for u in curve["keyframe_list"]]
                if times != sorted(set(times)):
                    issues.append(f"{label}: unsorted/duplicate keyframe times {s.get('id')}")
        for a in entries(d):
            walk(a["draft"], inherited | set(ids), label+"/"+a["id"])
    walk(doc, set(), "main")
    if issues:
        raise ValueError("\n".join(issues[:15]))
    return summary(doc)


def changes(a, b, path=""):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k in a and k in b:
                yield from changes(a[k], b[k], path+"/"+k)
            else:
                yield path+"/"+k
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            yield path+f" (length {len(a)} -> {len(b)})"
        for i, (x, y) in enumerate(zip(a, b)):
            yield from changes(x, y, path+"/"+str(i))
    elif a != b:
        yield path


def add_zoom(seg, points):
    """Add relative zoom keys to one previously unanimated, forward 1x clip."""
    import pyJianYingDraft as j
    if seg.get("reverse") or seg.get("speed", 1) != 1 or not seg.get("uniform_scale", {}).get("on", True):
        raise ValueError("Handle speed, reverse and independent axes separately")
    source = seg["source_timerange"]
    scale = seg["clip"]["scale"]
    if scale["x"] != scale["y"] or abs(source["duration"]-seg["target_timerange"]["duration"]) > 2:
        raise ValueError("Check axis or time mapping")
    curves = seg.setdefault("common_keyframes", [])
    if any("Scale" in k["property_type"] for k in curves):
        raise ValueError("Merge with existing scale keys explicitly")
    from pyJianYingDraft.keyframe import KeyframeList
    k = KeyframeList(j.KeyframeProperty.scale_x)
    last = -1
    for us, multiplier in points:
        if not (type(us) is int and last < us < source["duration"] and
                type(multiplier) in (int, float) and math.isfinite(multiplier) and multiplier > 0):
            raise ValueError("Expected ascending in-clip microseconds and positive factors")
        k.add_keyframe(source["start"]+us, scale["x"]*multiplier)
        last = us
    if last < 0:
        raise ValueError("No keyframes")
    curves.append(k.export_json())


def append_layer(doc, kind, name, clips, *, render_index=None):
    """Append pyJianYingDraft segments as one independent, named track."""
    import pyJianYingDraft as j
    if not clips or any(t.get("name")==name for t in doc["tracks"]):
        raise ValueError("Need clips and a unique layer name")
    canvas = doc["canvas_config"]
    pack = j.ScriptFile(canvas["width"], canvas["height"], round(doc["fps"]), True)
    track = pack.append_track(j.TrackSpec(getattr(j.TrackType, kind), name))
    for clip in clips:
        pack.add_segment(clip, track)
    delta = json.loads(pack.dumps())
    new, = delta["tracks"]
    # 0.3.1 text segments can reference a speed omitted by ScriptFile.dumps().
    speeds = delta["materials"].setdefault("speeds", [])
    for clip in clips:
        speed = getattr(clip, "speed", None)
        if speed and speed.global_id in clip.extra_material_refs and not any(v["id"]==speed.global_id for v in speeds):
            speeds.append(speed.export_json())
    if delta["duration"] > doc["duration"]+2:
        raise ValueError("Adjust timeline duration explicitly before extending")
    if render_index is None:
        render_index = max((s.get("render_index",0) for s in segments(doc)),default=0)+1
    for seg in new["segments"]:
        seg["render_index"] = render_index if kind!="audio" else 0
        seg["track_render_index"] = len(doc["tracks"])
    candidate = copy.deepcopy(doc)
    candidate["tracks"].append(new)
    for key, group in delta["materials"].items():
        if group:
            candidate["materials"].setdefault(key,[]).extend(group)
    check(candidate)
    doc.update(tracks=candidate["tracks"], materials=candidate["materials"])
    return new["id"]


def _index_media(doc, meta, dst, stage, now):
    """Link timeline references to local library records in the new project."""
    pool = next(g["value"] for g in meta["draft_materials"] if g.get("type") == 0)
    ids = {}
    by_path = {}
    total = 0
    for group in ("videos","audios"):
        for m in doc["materials"].get(group, []):
            if not m.get("path") or m.get("type") not in ("photo","video","audio","music","extract_music"):
                continue
            path = Path(m["path"])
            if not path.is_absolute():
                continue
            local = stage/path.relative_to(dst) if path.is_relative_to(dst) else path
            if not local.is_file():
                continue
            kind = "music" if group == "audios" else m["type"]
            key = (path,kind)
            mid = m.get("local_material_id") or by_path.get(key) or str(uuid.uuid4())
            if mid in ids and ids[mid] != key:
                raise ValueError("One library ID points to different media")
            m["local_material_id"] = mid
            if mid in ids:
                continue
            ids[mid] = key
            info = local.stat()
            if key not in by_path:
                total += info.st_size
            by_path[key] = mid
            duration = m.get("duration",0)
            pool.append(dict(id=mid, file_Path=path.as_posix(), extra_info=path.name, metetype=kind,
                             duration=duration, type=0, item_source=1, md5="", create_time=int(info.st_mtime),
                             import_time=now//1000000, import_time_ms=now+len(pool),
                             width=m.get("width",0), height=m.get("height",0),
                             roughcut_time_range=dict(start=0,duration=duration),
                             sub_time_range=dict(start=-1,duration=-1)))
    meta["draft_timeline_materials_size_"] = total


def build(doc, root, dst, *, allow_missing_cache=False):
    import pyJianYingDraft as j
    check(doc)
    root = root.resolve(strict=True)
    dst = dst.absolute()
    if not root.is_dir() or not dst.parent.is_dir() or dst.exists() or dst.is_symlink():
        raise ValueError("Need a source directory and an unused destination in an existing parent")
    if dst.resolve().is_relative_to(root) or dst.name in (".", ".."):
        raise ValueError("Destination must be outside the source")
    canvas = doc["canvas_config"]
    if min(canvas["width"], canvas["height"], doc["fps"]) <= 0:
        raise ValueError("Resolve canvas dimensions and frame rate first")
    # Generate an isolated skeleton. Only publish after validation.
    with tempfile.TemporaryDirectory(dir=dst.parent, prefix=".jy-stage-") as tmp:
        stage = Path(tmp)/dst.name
        script = j.DraftFolder(tmp).create_draft(dst.name, canvas["width"], canvas["height"],
                                                fps=round(doc["fps"]))
        script.save()
        files = {}
        def remap(value, key=""):
            if isinstance(value, list):
                return [remap(x, key) for x in value]
            if isinstance(value, dict):
                return {k: remap(v, k) for k, v in value.items()}
            if not isinstance(value, str) or not value or not (key=="path" or key.endswith("_path")):
                return value
            text = value.replace(chr(92), "/")
            text = re.sub(r"^##_draftpath_placeholder_[^/]+_##(?=/)", lambda _:root.as_posix(), text)
            if "://" in text:
                return value
            f = Path(text)
            if ".." in f.parts:
                raise ValueError(f"Review relative traversal: {key}")
            if not f.is_absolute():
                if f.drive or f.anchor or re.match(r"^[A-Za-z]:", text):
                    raise ValueError("Resolve foreign drive paths before building")
                f = root/f
            if f.is_relative_to(dst.resolve()) and f.relative_to(dst.resolve()) in files:
                return f.as_posix()
            if f.is_relative_to(root):
                rel = f.relative_to(root)
                if allow_missing_cache and key=="production_path" and not f.exists() and f.resolve().is_relative_to(root):
                    print("WARNING: missing processing cache; verify in editor:", rel)
                    return (dst/rel).as_posix()
                if not f.resolve().is_relative_to(root) or not f.is_file():
                    raise ValueError(f"Review internal file: {f}")
                if len(rel.parts)==1 and (rel.name.lower().startswith("draft_") or rel.suffix.lower() in (".json",".dat",".db")):
                    raise ValueError(f"Review metadata path: {rel}")
                files[rel] = f
                return (dst/rel).as_posix()
            if not f.exists():
                raise ValueError(f"Missing external resource: {f}")
            return value
        out = remap(doc)
        out["id"] = str(uuid.uuid4()).upper()
        out["name"] = dst.name
        if "path" in out:
            out["path"] = ""
        # Mirror edits inside existing native subdraft wrappers as well.
        nested = {}
        def collect(d):
            for a in entries(d):
                if a.get("draft_file_path"):
                    rel = Path(a["draft_file_path"]).relative_to(dst)
                    if rel.parts[0]!="subdraft" or rel.name!="draft_content.json":
                        raise ValueError("Unexpected child draft path")
                    if rel in nested and nested[rel]!=a["draft"]:
                        raise ValueError("Different edits to one shared child need separate assets")
                    nested[rel] = a["draft"]
                collect(a["draft"])
        collect(out)
        prepared = {}
        for rel, child in nested.items():
            wrapper = read(files[rel])
            matches = [a for a in entries(wrapper) if a["draft"]["id"]==rel.parent.name]
            if len(matches)!=1:
                raise ValueError(f"Cannot identify nested timeline: {rel}")
            for a in entries(wrapper):
                key = Path(a["draft_file_path"].replace(chr(92), "/"))
                if key.is_relative_to(root) and key.relative_to(root) in nested:
                    a["draft"] = dict(nested[key.relative_to(root)], id=a["draft"]["id"])
            matches[0]["draft"] = dict(child, id=rel.parent.name)
            prepared[rel] = remap(wrapper)
        for rel, src in files.items():
            target = stage/rel
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                raise ValueError(f"Resource collision: {rel}")
            if rel in prepared:
                write(target, prepared[rel])
            else:
                shutil.copy2(src, target)
        if (root/"draft_cover.jpg").is_file() and not (stage/"draft_cover.jpg").exists():
            shutil.copy2(root/"draft_cover.jpg", stage/"draft_cover.jpg")
        meta = read(stage/"draft_meta_info.json")
        now = time.time_ns()//1000
        meta.update(draft_name=dst.name, draft_fold_path=dst.as_posix(),
                    draft_root_path=dst.parent.as_posix(), draft_id=out["id"],
                    tm_duration=out["duration"], tm_draft_create=now, tm_draft_modified=now)
        _index_media(out, meta, dst, stage, now)
        for name, obj in (("draft_meta_info.json",meta),("draft_content.json",out)):
            f = stage/name
            f.write_text(json.dumps(obj,ensure_ascii=False,allow_nan=False), encoding="utf-8")
            if read(f)!=obj:
                raise ValueError("Serialization mismatch")
        check(out)
        if dst.exists() or dst.is_symlink():
            raise FileExistsError(dst)
        stage.rename(dst)
    print(dst)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="cmd", required=True)
    for name in ("inspect","extract","check","build"):
        sub = commands.add_parser(name)
        sub.add_argument("source", type=Path)
        if name=="extract":
            sub.add_argument("--entry")
            sub.add_argument("--out", type=Path, required=True)
        if name=="check":
            sub.add_argument("--against", type=Path)
        if name=="build":
            sub.add_argument("--allow-missing-cache", action="store_true")
            sub.add_argument("--root", type=Path, required=True)
            sub.add_argument("--dest", type=Path, required=True)
    args = parser.parse_args()
    if args.cmd=="inspect":
        return inspect_project(args.source)
    doc = read(args.source)
    if args.cmd=="extract":
        out = extract(doc,args.entry)
        print(check(out))
        write(args.out,out)
    elif args.cmd=="check":
        print(check(doc))
        if args.against:
            diff = list(changes(read(args.against),doc))
            print("Changed paths:",len(diff))
            print(*diff[:60],sep="\n")
    else:
        build(doc,args.root,args.dest,allow_missing_cache=args.allow_missing_cache)


if __name__=="__main__":
    main()
