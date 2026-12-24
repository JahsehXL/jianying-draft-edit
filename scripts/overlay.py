"""Place rendered media on a separate Jianying video track. FFprobe required."""
import argparse
import json
import subprocess
from pathlib import Path
from draft import append_layer, read, write


def probe(f):
    raw = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
        "stream=codec_type,codec_name,width,height,pix_fmt,duration:format=duration",
        "-of", "json", str(f)])
    data = json.loads(raw)
    v = next(x for x in data["streams"] if x["codec_type"] == "video")
    return v, float(v.get("duration") or data["format"]["duration"])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("timeline", type=Path)
    p.add_argument("media", type=Path)
    p.add_argument("--start", type=float, required=True, help="Seconds in the target timeline")
    p.add_argument("--length", type=float, help="Seconds, default to media length")
    p.add_argument("--name", default="HyperFrames")
    p.add_argument("--opaque", action="store_true", help="Allow an opaque full-frame insert")
    p.add_argument("--render-index", type=int)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    if args.out.exists() or args.out.is_symlink():
        p.error("Choose a new output file")
    import pyJianYingDraft as j
    doc = read(args.timeline)
    media = args.media.resolve(strict=True)
    v, seconds = probe(media)
    print(v)
    pix = v.get("pix_fmt","")
    if not args.opaque and not pix.startswith(("yuva","gbrap","rgba","bgra","argb","abgr","ya")):
        p.error("No decoded alpha format. Verify the render or use --opaque for an intended full-frame insert")
    canvas = doc["canvas_config"]
    if v["width"]*canvas["height"] != v["height"]*canvas["width"]:
        p.error("Match the composition and timeline aspect ratios first")
    fps = doc["fps"]
    length = seconds if args.length is None else args.length
    if args.start < 0 or length <= 0 or length > seconds+0.00001:
        p.error("Check placement and source duration")
    first, count = round(args.start*fps), round(length*fps)
    if count < 1:
        p.error("Clip shorter than one frame")
    start = round(first*1e6/fps)
    end = min(round((first+count)*1e6/fps), start + round(seconds*1e6))
    seg = j.VideoSegment(str(media), j.Timerange(start,end-start), volume=0)
    append_layer(doc,"video",args.name,[seg],render_index=args.render_index)
    write(args.out,doc)
    print("Muted layer added (us)",start,end)


if __name__=="__main__":
    main()
