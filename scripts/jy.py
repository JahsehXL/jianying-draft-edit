"""One JSON request in, one JSON response out. Paths are relative to the working directory."""
import contextlib
import hashlib
import importlib.metadata
import io
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys

import draft
import native_ops
import styling
import precision
import catalog

VERSION = "0.5.0"
FIELDS = {
    "doctor": ("", ""),
    "resources": ("kind", "query limit free offset"),
    "locate": ("root query", ""),
    "cached": ("root kind name", ""),
    "prepare": ("root job", ""),
    "stage": ("root job input", ""),
    "apply": ("root job token", ""),
    "restore": ("root job token", ""),
    "capabilities": ("", ""),
    "inspect": ("root", "start end limit offset"),
    "extract": ("input out", "entry"),
    "describe": ("input", "offset limit start end"),
    "check": ("input", "against"),
    "create": ("root spec", "out operations dry_run"),
    "edit_plan": ("input plan", "root out dry_run"),
    "edit": ("input operations", "root out dry_run"),
    "review": ("input root out", "mode fix baseline start duration fps no_ocr"),
    "build": ("input root out", ""),
}


def _has_cjk_font():
    candidates = [
        os.getenv("REVIEW_FONT"),
        "C:/Windows/Fonts/msyhbd.ttc",
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "/System/Library/Fonts/PingFang.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    ]
    return any(p and Path(p).is_file() for p in candidates)


def doctor():
    packages = {}
    for name in ("pyJianYingDraft", "numpy", "Pillow", "av", "opencv-python",
                 "rapidocr_onnxruntime", "faster-whisper"):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = None
    try:
        catalogs = {k:len(v) for k,v in catalog._extra().items()}
    except (ValueError, OSError, EOFError) as e:
        catalogs = dict(error=str(e))
    return dict(version=VERSION, python=sys.version.split()[0], packages=packages, catalogs=catalogs,
                tools={k: bool(shutil.which(k)) for k in ("ffmpeg", "ffprobe")},
                cjk_font=_has_cjk_font())


def describe(doc, offset=0, limit=100, start=0, end=None):
    if end is None:
        end = doc["duration"]/1e6
    if any(type(x) not in (int,float) or not math.isfinite(x) for x in (start,end)) or not 0 <= start < end:
        raise ValueError("Expected a positive time window in seconds")
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 500:
        raise ValueError("Use offset >= 0, limit 1..500")
    pool = {m["id"]: (group, m) for group, items_list in doc["materials"].items()
            if isinstance(items_list, list)
            for m in items_list if isinstance(m, dict) and "id" in m}
    count, items = 0, []
    for i, track in enumerate(doc["tracks"]):
        track_type = track.get("type")
        for seg in track["segments"]:
            t = seg["target_timerange"]
            if t["start"] >= round(end*1e6) or t["start"]+t["duration"] <= round(start*1e6):
                continue
            count += 1
            if count <= offset or len(items) == limit:
                continue
            group, mat = pool[seg["material_id"]]
            t = seg["target_timerange"]
            mtype = mat.get("type")
            row = dict(id=seg["id"], track=i, track_type=track_type, name=track.get("name"),
                       type=mtype, start=t["start"]/1e6, duration=t["duration"]/1e6,
                       animated=bool(seg.get("common_keyframes") or seg.get("keyframe_refs")))
            if doc.get("fps"):
                row["frames"] = [round(x * doc["fps"]/1e6) for x in (t["start"],t["start"]+t["duration"])]
            if "volume" in seg and group in ("audios", "videos") and mtype != "photo":
                row["volume"] = round(seg["volume"], 4) if isinstance(seg["volume"], (int, float)) else seg["volume"]
            if seg.get("speed", 1) != 1:
                row["speed"] = seg["speed"]
            if seg.get("clip") and group != "audios":
                c = seg["clip"]
                sc = c.get("scale") or {}
                tr = c.get("transform") or {}
                sx, sy = sc.get("x", 1), sc.get("y", 1)
                row["clip"] = dict(
                    scale=sx if sx == sy else [sx, sy],
                    x=tr.get("x", 0),
                    y=tr.get("y", 0),
                    rotation=c.get("rotation", 0),
                    opacity=c.get("alpha", 1),
                )
            if any(pool.get(ref, (None, None))[0] == "transitions"
                   for ref in seg.get("extra_material_refs", [])):
                row["has_transition"] = True
            if mtype in ("text", "subtitle"):
                try:
                    row["text"] = json.loads(mat["content"])["text"][:500]
                except (KeyError, ValueError, TypeError):
                    row["text"] = None
            if mat.get("path"):
                row["media"] = Path(mat["path"]).name
            items.append(row)
    result = dict(summary=draft.summary(doc), total=count, segments=items, offset=offset)
    canvas = doc.get("canvas_config")
    if isinstance(canvas, dict) and "width" in canvas and "height" in canvas:
        result["canvas"] = dict(width=canvas["width"], height=canvas["height"], fps=doc.get("fps"))
    return result


def compare(before, after):
    changes = list(draft.changes(before, after))
    return dict(count=len(changes), paths=changes[:80])


def read_json(path):
    data = path.read_bytes()
    return json.loads(data.decode("utf-8-sig")), hashlib.sha256(data).hexdigest()


def run_review(req, source, root, out):
    args = [sys.executable, "-B", str(Path(__file__).with_name("review.py")),
            str(source), "--root", str(root), "--out", str(out)]
    if req.get("mode", "standard") not in ("standard", "quick", "fine"):
        raise ValueError("Invalid review mode")
    if "mode" in req:
        args.append("--mode=" + req["mode"])
    for field in ("start", "duration"):
        if field in req:
            val = req[field]
            if type(val) not in (int, float) or not math.isfinite(val):
                raise ValueError(field + " must be a finite number")
            args.append("--" + field + "=" + str(val))
    if "fps" in req:
        fps = req["fps"]
        if type(fps) is not int or not 1 <= fps <= 60:
            raise ValueError("fps must be an integer between 1 and 60")
        args.append("--fps=" + str(fps))
    if "baseline" in req:
        args.append("--baseline=" + str(Path(req["baseline"]).resolve(strict=True)))
    if req.get("no_ocr"):
        args.append("--no-ocr")
    fixes = req.get("fix", [])
    if not isinstance(fixes, list) or any(x not in ("titles", "duplicates", "captions") for x in fixes):
        raise ValueError("fix must be an array of titles, duplicates or captions")
    if fixes:
        args.extend(["--fix", *fixes])
    proc = subprocess.run(args, capture_output=True, timeout=900)
    if proc.returncode:
        raise ValueError(proc.stderr.decode("utf8", "replace")[-1200:])
    report = draft.read(out/"report.json")
    before_video = report["before"].get("video", {})
    boards = {
        stage: [b for b in ("overview", "details", "source") if (out/stage/(b+".jpg")).is_file()]
        for stage in ("before", "after") if (out/stage).is_dir()
    }
    return dict(report=str(out/"report.json"), mode=report["mode"], seconds=report["duration"],
                total_seconds=report["total"], notes=report["notes"],
                findings=report["before"]["findings"][:40], structure=report["before"]["structure"][:40],
                video=dict(frames=before_video.get("frames", 0),
                           black=before_video.get("black", [])[:40],
                           abrupt_change=before_video.get("abrupt_change", [])[:40]),
                audio=report["before"].get("audio", {}).get("issues", [])[:40],
                audio_warnings=report["before"].get("audio", {}).get("warnings", []),
                ocr=report["ocr"], edits=report.get("edits", [])[:40],
                resolved=report.get("resolved", [])[:40],
                layout_warnings=report.get("layout_warnings", [])[:40],
                remaining=report.get("after", {}).get("findings", [])[:40],
                new_warnings=report.get("new_warnings", [])[:40],
                boards=boards,
                preview=str(out/"before"/"preview.mp4") if (out/"before"/"preview.mp4").is_file() else None,
                after_preview=str(out/"after"/"preview.mp4") if (out/"after"/"preview.mp4").is_file() else None,
                candidate=str(out/"candidate.json") if (out/"candidate.json").exists() else None)


def execute(req):
    if not isinstance(req, dict) or req.get("action") not in FIELDS:
        raise ValueError("Unknown action. Run jy.py capabilities")
    action = req["action"]
    required, optional = (set(f.split()) for f in FIELDS[action])
    if required - req.keys():
        raise ValueError(f"Required: {sorted(required - req.keys())}")
    unknown = set(req) - required - optional - {"action", "version"}
    if "input" in required:
        unknown.discard("sha256")
    if unknown:
        raise ValueError(f"Unexpected fields: {sorted(unknown)}")
    if type(req.get("version", 1)) is not int or req.get("version", 1) != 1:
        raise ValueError("Expected protocol version 1")
    for key in ("dry_run", "no_ocr"):
        if type(req.get(key, False)) is not bool:
            raise ValueError(key + " must be boolean")
    if action == "doctor":
        return doctor()
    if action == "capabilities":
        import assemble
        import edits
        return dict(protocol=1, version=VERSION, time_unit="seconds",
                    actions={k: dict(required=r.split(), optional=o.split()) for k, (r, o) in FIELDS.items()},
                    operations={**edits.OPS, **assemble.OPS, **native_ops.OPS, **styling.OPS, **precision.OPS},
                    resource_kinds=list(catalog.ENUMS)+list(catalog.EXTRA))
    if action == "resources":
        return catalog.search(req["kind"], req.get("query", ""), req.get("limit", 50),
                              req.get("free", False), req.get("offset", 0))
    for key in ("root", "job", "input", "out", "baseline", "against"):
        if key in req and (not isinstance(req[key], str) or not req[key].strip()):
            raise ValueError("Expected a path for " + key)
    if action == "cached":
        return catalog.cached(req["root"], req["kind"], req["name"])
    if action == "locate":
        return dict(paths=precision.locate(Path(req["root"]), req["query"]))
    if action in ("prepare", "stage", "apply", "restore"):
        import transaction
        root, job = (Path(req[k]).absolute() for k in ("root", "job"))
        if action == "prepare":
            return transaction.prepare(root, job)
        if action == "stage":
            return transaction.stage(root, job, Path(req["input"]).absolute(), sha256=req.get("sha256"))
        return getattr(transaction, action)(root, job, req["token"])
    root = Path(req.get("root", ".")).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("root must be a directory")
    if action == "inspect":
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            draft.inspect_project(root)
        result = dict(timelines=[json.loads(s) for s in output.getvalue().splitlines()])
        if req.keys() & {"start","end","limit","offset"}:
            timeline,digest = read_json(root/"draft_content.json")
            draft.check(timeline)
            result.update(describe(timeline,req.get("offset",0),req.get("limit",100),
                                   req.get("start",0),req.get("end")),sha256=digest)
        return result
    dry = req.get("dry_run", False)
    out = Path(req["out"]).absolute() if "out" in req else None
    if dry and out is not None:
        raise ValueError("Omit out for dry_run")
    if action in ("create", "edit", "edit_plan") and not dry and out is None:
        raise ValueError("Supply a new out path or dry_run: true")
    if out and (out.exists() or out.is_symlink()):
        raise FileExistsError("Output already exists: " + str(out))
    if out and not out.parent.is_dir():
        raise ValueError("Output parent directory must exist: " + str(out.parent))
    if out and action not in ("review", "build") and out.suffix.lower() != ".json":
        raise ValueError("Timeline output must end in .json")
    if action == "create":
        import assemble
        import recipe
        spec = req["spec"]
        if not isinstance(spec, dict):
            raise ValueError("Expected a spec object")
        plan = ("captions" in spec or "audio" in spec or "mask_template" in spec or "allow_uncached" in spec
                or any(isinstance(r,dict) and ("op" not in r or {"filter","effect","mask"} & r.keys())
                       for r in spec.get("clips",[])))
        doc = recipe.create(spec, root) if plan else assemble.create(spec, root)
    else:
        source = Path(req["input"]).resolve(strict=True)
        doc, digest = read_json(source)
        if "sha256" in req and req["sha256"] != digest:
            raise ValueError("Source changed. Describe it again.")
        if action == "extract":
            doc = draft.extract(doc, req.get("entry"))
        draft.check(doc)
        if action == "describe":
            return dict(describe(doc, req.get("offset", 0), req.get("limit", 100), req.get("start", 0), req.get("end")), sha256=digest)
        if action == "check":
            result = dict(summary=draft.summary(doc), sha256=digest)
            if "against" in req:
                result["changes"] = compare(draft.read(req["against"]), doc)
            return result
        if action == "review":
            return run_review(req, source, root, out)
        if action == "build":
            draft.build(doc, root, out)
            return dict(path=str(out), summary=draft.summary(draft.read(out/"draft_content.json")))
    initial = doc
    if action == "edit_plan":
        doc = precision.apply_plan(doc,req["plan"],root)
    ops = req.get("operations", [])
    if not isinstance(ops, list) or (action == "edit" and not ops):
        raise ValueError("Expected non-empty operations array")
    if ops:
        import edits
        import assemble
        def flush(current, pending, start_idx):
            try:
                return edits.apply(current, pending, start_index=start_idx)
            except ValueError as e:
                msg = str(e)
                if msg.startswith("operations["):
                    raise
                end_idx = start_idx + len(pending) - 1
                span = str(start_idx) if start_idx == end_idx else f"{start_idx}..{end_idx}"
                raise ValueError(f"operations[{span}]: {msg}") from e

        modules = {name: module for module in (native_ops, styling, precision) for name in module.OPS}
        batch, batch_start = [], 0
        for i, op in enumerate(ops):
            if not isinstance(op, dict) or not isinstance(op.get("op"), str):
                raise ValueError(f"operations[{i}]: Operation needs op")
            if op["op"] in assemble.OPS or op["op"] in modules:
                if batch:
                    doc = flush(doc, batch, batch_start)
                    batch = []
                try:
                    if op["op"] in modules:
                        if op["op"] == "replace_media" and "root" not in req:
                            raise ValueError("Set root to resolve replacement media")
                        doc = modules[op["op"]].apply(doc, op, root)
                        continue
                    if "root" not in req:
                        raise ValueError("Set root to resolve added media")
                    doc = assemble.insert(doc, op, root)
                except Exception as e:
                    raise ValueError(f"operations[{i}]: {e}") from e
            else:
                if not batch:
                    batch_start = i
                batch.append(op)
        if batch:
            doc = flush(doc, batch, batch_start)
    draft.check(doc)
    result = describe(doc, limit=40)
    result.update(dry_run=dry, changes=compare(initial, doc))
    if not dry:
        data = json.dumps(doc, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
        with out.open("xb") as file:
            file.write(data)
        result.update(path=str(out), sha256=hashlib.sha256(data).hexdigest())
    return result


def response(req):
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            data = execute(req)
        return {"ok": True, "result": data}
    except Exception as e:
        return {"ok": False, "error": {"type": type(e).__name__, "message": str(e)}}


def main():
    args = sys.argv[1:]
    if args in (["-h"], ["--help"]):
        print("python scripts/jy.py doctor | capabilities | request.json | - (JSON stdin)")
        return 0
    try:
        if args in (["doctor"], ["capabilities"]):
            req = {"action": args[0]}
        elif not args or args == ["-"]:
            req = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
        elif len(args) == 1:
            req = draft.read(args[0])
        else:
            raise ValueError("Expected a single request file, '-' or capabilities")
        payload = response(req)
        output = json.dumps(payload, ensure_ascii=False, allow_nan=False)
    except Exception as e:
        payload = {"ok": False, "error": {"type": type(e).__name__, "message": str(e)}}
        output = json.dumps(payload, ensure_ascii=False)
    sys.stdout.buffer.write(output.encode("utf-8") + b"\n")
    return 0 if payload["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
