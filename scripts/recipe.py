"""One-pass recipe for multiple tracks with per-row local styling."""
from pathlib import Path

import assemble
import draft
import edits
import native_ops
import styling


def _style(kind, value, sid, duration, allow):
    if not isinstance(value,(str,dict)):
        raise ValueError("A style must be an exact name or an object")
    data = dict(name=value) if isinstance(value, str) else dict(value)
    if data.keys() & {"id", "op", "phase"}:
        raise ValueError("A recipe cannot change the style target")
    data.setdefault("allow_uncached", allow)
    if kind in ("intro", "outro", "loop"):
        data["phase"] = dict(intro="in",outro="out",loop="loop")[kind]
        data.setdefault("duration", duration if kind=="loop" else min(.5,duration/2))
        kind = "text_animation"
    elif kind == "effect":
        kind = "video_effect"
    elif kind == "transition":
        data.setdefault("duration", min(.25,duration/2))
    return dict(data, op=kind, id=sid)


def _captions(doc, rows, allow):
    import pyJianYingDraft as j
    tracks, ops = {}, []
    for row in rows:
        extra = row.keys() - {"start","duration","track","text","x","y","size","bold","color",
                               "highlight","flower","intro","outro","loop"}
        if extra or ("flower" in row and "highlight" in row) or ("color" in row and "highlight" not in row):
            raise ValueError("Check caption fields, flower and highlight are mutually exclusive")
        text = edits._text(row["text"])
        name = edits._text(row.get("track","Captions"))
        start, duration = (assemble._time(row[k],k) for k in ("start","duration"))
        if duration <= 0 or start+duration > doc["duration"]+2 or type(row.get("bold",True)) is not bool:
            raise ValueError("Check caption range or bold flag")
        style = j.TextStyle(size=edits._number(row.get("size",8),"size",.1,300),align=1,bold=row.get("bold",True))
        pos = j.ClipSettings(transform_x=edits._number(row.get("x",0),"x",-1,1),
                             transform_y=edits._number(row.get("y",-.65),"y",-1,1))
        clip = j.TextSegment(text,j.Timerange(start,duration),style=style,clip_settings=pos)
        tracks.setdefault(name,[]).append((start,duration,clip,row))
    for name, group in tracks.items():
        group.sort(key=lambda entry:entry[0])
        if any(a[0]+a[1]>b[0]+2 for a,b in zip(group,group[1:])):
            raise ValueError("Overlapping captions on one track")
        draft.append_layer(doc,"text",name,[item[2] for item in group])
        for seg,(_,duration,_,row) in zip(doc["tracks"][-1]["segments"],group,strict=True):
            sid = seg["id"]
            if "highlight" in row:
                ops.append(dict(op="highlight",id=sid,old=row["text"],keyword=row["highlight"],
                                color=row.get("color","#FFC229")))
            for key in ("flower","intro","outro","loop"):
                if key in row:
                    ops.append(_style(key,row[key],sid,duration/1e6,allow))
    return ops


def _mask(data, template, mat, seg):
    if not isinstance(data,dict) or data.get("type","矩形") != "矩形":
        raise ValueError("Only rectangle masks are supported")
    params = dict(data)
    params.pop("type",None)
    keys = params.pop("keys",[])
    w,h = mat["width"],mat["height"]
    state = dict(center_x=0,center_y=0,width=w*edits._number(params.pop("rect_width",1),"rect_width",.0001,1),
                 height=h*edits._number(params.pop("size",1),"size",.0001,1),rotation=0,feather=0)
    if params.keys()-state.keys() or not isinstance(keys,list):
        raise ValueError("Unsupported mask parameters")
    state.update(params)
    points = []
    for frame in keys:
        if frame.keys() - state.keys() - {"t"}:
            raise ValueError("Unexpected mask keyframe fields")
        t = frame["t"]
        state.update({k:v for k,v in frame.items() if k!="t"})
        x,y,width,height,angle,feather = (edits._number(state[k],k) for k in state)
        points.append([t,2*x/w,2*y/h,width/w,height/h,angle,feather/100])
    if not points:
        return _mask(dict(state,keys=[{"t":0}]),template,mat,seg)
    if points[-1][0] == seg["target_timerange"]["duration"]/1e6:
        points[-1][0] -= .000001
    if len(points)==1:
        if points[0][0]!=0:
            raise ValueError("Single mask point must start at zero")
        points.append([(seg["target_timerange"]["duration"]-1)/1e6,*points[0][1:]])
    return dict(op="rectangle", id=seg["id"],template=template,points=points,easing="linear")


def create(spec, root):
    if spec.keys() - {"width","height","fps","clips","captions","audio","allow_uncached","mask_template"}:
        raise ValueError("Unknown recipe fields")
    allow = spec.get("allow_uncached",False)
    if type(allow) is not bool or not spec.get("clips") or any(
            not isinstance(spec.get(k,[]),list) for k in ("clips","audio","captions")):
        raise ValueError("Expected clip list, optional audio and captions lists, and boolean allow_uncached")
    inputs, modifiers = [], []
    for group in ("clips","audio"):
        for raw in spec.get(group,[]):
            entry = dict(raw)
            if group=="audio":
                entry.setdefault("op","add_audio")
                if entry["op"] != "add_audio":
                    raise ValueError("Only audio is accepted in audio")
            elif "op" not in entry:
                entry["op"] = "add_image" if Path(entry["path"]).suffix.lower() in assemble._IMAGE_SUFFIXES else "add_video"
            extra = {key: entry.pop(key) for key in ("filter","effect","mask","transition") if key in entry}
            if "transition_duration" in entry:
                if not isinstance(extra.get("transition"),str):
                    raise ValueError("transition_duration needs a transition name")
                extra["transition"] = dict(name=extra["transition"],duration=entry.pop("transition_duration"))
            inputs.append(entry)
            modifiers.append(extra)
    base = dict(width=spec["width"],height=spec["height"],fps=spec.get("fps",30),clips=inputs[:1])
    doc = assemble.create(base,root)
    ops = []
    for i,(entry,extra) in enumerate(zip(inputs,modifiers)):
        if i:
            previous = {s["id"] for s in draft.segments(doc)}
            doc = assemble.insert(doc,entry,root)
            seg, = [s for s in draft.segments(doc) if s["id"] not in previous]
        else:
            seg, = draft.segments(doc)
        for kind,value in extra.items():
            if kind=="mask":
                mat = edits._materials(doc)[seg["material_id"]][1]
                ops.append(_mask(value,spec.get("mask_template"),mat,seg))
            else:
                ops.append(_style(kind,value,seg["id"],seg["target_timerange"]["duration"]/1e6,allow))
    ops.extend(_captions(doc,spec.get("captions",[]),allow))
    for op in ops:
        if op["op"]=="highlight":
            doc = edits.apply(doc,[op])
        else:
            doc = (native_ops if op["op"]=="rectangle" else styling).apply(doc,op,root)
    draft.check(doc)
    return doc
