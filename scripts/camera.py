"""Plan restrained, subject-anchored dialogue zooms and apply to a copy."""
import argparse
import hashlib
import math
from pathlib import Path

import draft


def select(doc, sid):
    draft.check(doc)
    matches = [s for s in draft.segments(doc) if s["id"] == sid]
    if len(matches) != 1:
        raise ValueError("Expected one top-level segment")
    s = matches[0]
    m = next(m for m in doc["materials"]["videos"] if m["id"] == s["material_id"])
    c = s["clip"]
    src, dst = s["source_timerange"], s["target_timerange"]
    if (m.get("type") != "video" or not m.get("path") or not s.get("visible", True)
            or s.get("reverse") or s.get("speed", 1) != 1 or s.get("common_keyframes")
            or s.get("keyframe_refs") or c.get("rotation") or any(c.get("flip", {}).values())
            or not s.get("uniform_scale", {}).get("on", True)
            or c["scale"]["x"] != c["scale"]["y"] or abs(src["duration"]-dst["duration"]) > 2
            or any(n != int(key.startswith("lower") if key.endswith("y") else "right" in key)
                   for key, n in (m.get("crop") or {}).items())):
        raise ValueError("Requires plain, unanimated, uncropped, forward 1x video")
    return s, m


def track(frames, box):
    """Track the initial feature set. Abort instead of reacquiring a different person."""
    import cv2
    import numpy as np
    x, y, width, height = box
    if not (0 <= x < x+width <= 1 and 0 <= y < y+height <= 1):
        raise ValueError("Expected normalized source x y width height")
    result = []
    for t, gray in frames:
        h, w = gray.shape
        if not result:
            mask = np.zeros_like(gray)
            mask[int(y*h):int((y+height)*h), int(x*w):int((x+width)*w)] = 255
            pts = cv2.goodFeaturesToTrack(gray, 100, .008, 5, mask=mask)
            if pts is None or len(pts) < 8:
                return result, "insufficient_features"
            initial = len(pts)
        else:
            if cv2.absdiff(prev, gray).mean() > 44:
                return result, "shot_change"
            nxt, ok, err = cv2.calcOpticalFlowPyrLK(prev, gray, pts, None)
            back, valid, _ = cv2.calcOpticalFlowPyrLK(gray, prev, nxt, None)
            good = (ok.ravel() == 1) & (valid.ravel() == 1) & (err.ravel() < 24)
            good &= np.linalg.norm((back-pts)[:, 0], axis=1) < 1.5
            if good.sum() < max(6, .35*initial):
                return result, "lost"
            delta = (nxt-pts)[:, 0]
            shift = np.median(delta[good], axis=0)
            good &= np.linalg.norm(delta-shift, axis=1) < max(4, .012*w)
            if good.sum() < max(6, .35*initial) or np.linalg.norm(shift) > .15*w:
                return result, "unstable"
            pts = nxt[good]
            x += float(shift[0])/w
            y += float(shift[1])/h
        if not (0 <= x <= 1-width and 0 <= y <= 1-height):
            return result, "outside_source"
        result.append(dict(time=t, x=x+width/2, y=y+height/2, retained=round(len(pts)/initial, 3)))
        prev = gray
    return result, "complete"


def samples(path, start, end, source_delta):
    import cv2
    from review_video import Reader
    reader = Reader(path, start+source_delta)
    try:
        for i in range(math.ceil((end-start)*12)):
            t = start+i/12
            raw = reader.at(t+source_delta)
            yield t, cv2.cvtColor(cv2.resize(raw, (640, round(640*raw.shape[0]/raw.shape[1]))),
                                  cv2.COLOR_RGBA2GRAY)
    finally:
        reader.close()


def choose(peaks, start, end):
    selected = []
    for p in sorted(peaks, key=lambda q: -q["score"]):
        t = p["time"]
        if (p["score"] >= .67 and start+.23 <= t <= end-.41
                and all(abs(t-q["time"]) >= 1.05 for q in selected)):
            selected.append(p)
    return sorted(selected, key=lambda p: p["time"])


def motion(s, m, canvas, points, peaks, box, strength):
    """Anchor the tracked rectangle near its current screen position during each push."""
    if not 0 < strength <= .20:
        raise ValueError("Zoom increment must be between 0 and 0.20")
    c = s["clip"]
    z = c["scale"]["x"]
    ox, oy = (c["transform"][k] for k in "xy")
    aspect = (m["width"]/m["height"])/(canvas["width"]/canvas["height"])
    fx, fy = min(1, aspect)*z, min(1, 1/aspect)*z
    if fx < .9999 or fy < .9999 or abs(ox) > fx-1+.0001 or abs(oy) > fy-1+.0001:
        raise ValueError("Frame does not cover canvas")
    keys = []
    for peak in peaks:
        amp = strength*peak["score"]
        group = []
        for dt, weight in [(-.21, 0), (-.105, .48), (0, 1), (.10, .96), (.245, .43), (.39, 0)]:
            t = peak["time"]+dt
            anchor = min(points, key=lambda p: abs(p["time"]-t))
            dx, dy = (anchor["x"]*2-1)*fx, (1-anchor["y"]*2)*fy
            factor = 1+amp*weight
            def clamp(value, extent):
                limit = max(0, extent*factor-1)
                return min(limit, max(-limit, value))
            x = clamp(ox-dx*(factor-1), fx)
            y = clamp(oy-dy*(factor-1), fy)
            if (abs(dx*factor+x)+box[2]*fx*factor > .995
                    or abs(dy*factor+y)+box[3]*fy*factor > .995):
                break
            group.append([round(t*1e6)-s["target_timerange"]["start"], factor, x, y])
        else:
            keys.extend(group)
    return keys


def apply(doc, s, keys):
    from pyJianYingDraft import KeyframeProperty
    from pyJianYingDraft.keyframe import KeyframeList
    if not keys or any(not isinstance(k, (list, tuple)) or len(k) != 4
                       or any(type(v) not in (int, float) or not math.isfinite(v) for v in k)
                       or not 1 <= k[1] <= 1.2 for k in keys):
        raise ValueError("No usable camera plan")
    draft.add_zoom(s, [(k[0], k[1]) for k in keys])
    for axis, prop in [(2, KeyframeProperty.position_x), (3, KeyframeProperty.position_y)]:
        curve = KeyframeList(prop)
        for key in keys:
            curve.add_keyframe(s["source_timerange"]["start"]+key[0], key[axis])
        s["common_keyframes"].append(curve.export_json())
    draft.check(doc)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    plan, edit = sub.add_parser("plan"), sub.add_parser("apply")
    for cmd in (plan, edit):
        cmd.add_argument("timeline", type=Path)
        cmd.add_argument("--out", type=Path, required=True)
    edit.add_argument("--plan", type=Path, required=True)
    plan.add_argument("--root", required=True, type=Path)
    plan.add_argument("--segment", required=True)
    plan.add_argument("--box", type=float, nargs=4, required=True)
    plan.add_argument("--start", type=float, required=True)
    plan.add_argument("--duration", type=float, required=True)
    plan.add_argument("--voice", type=Path, required=True)
    plan.add_argument("--offset", type=float, required=True)
    plan.add_argument("--strength", type=float, default=.12)
    args = p.parse_args()
    doc = draft.read(args.timeline)
    digest = hashlib.sha256(args.timeline.read_bytes()).hexdigest()
    if args.action == "apply":
        data = draft.read(args.plan)
        if data["source_hash"] != digest:
            p.error("Timeline changed. Rebuild plan.")
        s, _ = select(doc, data["segment"])
        apply(doc, s, data["keys"])
        return draft.write(args.out, doc)
    import dialogue
    from review_video import path_of
    s, m = select(doc, args.segment)
    dst = s["target_timerange"]
    start, end = args.start, args.start+args.duration
    if not (0 < args.duration <= 30 and dst["start"]/1e6 <= start
            and end <= (dst["start"]+dst["duration"])/1e6):
        p.error("Choose up to 30 seconds within the segment")
    accents = dialogue.analyze(args.voice, args.offset)
    delta = (s["source_timerange"]["start"]-dst["start"])/1e6
    frames = samples(path_of(m["path"], args.root), start, end, delta)
    try:
        points, status = track(frames, args.box)
    finally:
        frames.close()
    limit = points[-1]["time"] if points else start
    peaks = choose(accents["peaks"], start, limit)
    keys = motion(s, m, doc["canvas_config"], points, peaks, args.box, args.strength)
    draft.write(args.out, dict(source_hash=digest, segment=args.segment, status=status,
                               box=args.box, track=points, dialogue=accents, selected=peaks, keys=keys))
    print(status, "samples", len(points), "zooms", len(keys)//6)


if __name__ == "__main__":
    main()
