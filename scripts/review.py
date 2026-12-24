"""Review a readable timeline locally. Candidate edits are isolated and rendered twice."""
import argparse, copy, json, math, re, uuid
from pathlib import Path
import numpy as np
from PIL import Image,ImageDraw
import draft
import review_video as v

def structure(d, result):
    ids=set()
    if not d.get("fps",0)>0: raise ValueError("Invalid frame rate")
    mats={m["id"]:m for m in d["materials"].get("videos",[])}
    for track in d["tracks"]:
        end=0
        for s in sorted(track["segments"],key=lambda s:s["target_timerange"]["start"]):
            sid=s["id"]
            target=s["target_timerange"]
            src=s.get("source_timerange")
            if sid in ids: raise ValueError("Duplicate segment "+sid)
            ids.add(sid)
            if target["start"]+2<end: result.append(["track_overlap",sid])
            end=max(end,target["start"]+target["duration"])
            if s.get("volume",1)<0: result.append(["negative_gain",sid])
            m=mats.get(s["material_id"])
            if src and m and m.get("type")=="video" and m.get("path"):
                if src["start"]<0 or (m.get("duration",0)>0 and src["start"]+src["duration"]>m["duration"]+2):
                    result.append(["source_range",sid])
                for k in s.get("common_keyframes",[]):
                    if any(not src["start"]-2<=p["time_offset"]<=src["start"]+src["duration"]+2
                           for p in k["keyframe_list"]):
                        result.append(["key_range",sid,k.get("property_type")])
    for child in draft.entries(d): structure(child["draft"],result)

def norm(t):
    return re.sub(r"[\W_]+","",t.casefold())

def scan(doc,root,out,start,duration,ratio,ocr,cache,notes):
    rows=v.flatten(doc,notes)
    active=[r for r in rows if r["a"]<start+duration and r["b"]>start]
    findings=[]
    def flag(r,code,**evidence):
        findings.append(dict(code=code,id=r["s"]["id"],time=round(r["a"],3),**evidence))
    texts=[r for r in active if "text" in r]
    for r in texts:
        t=(r["a"]+r["b"])/2
        h=v.text_height(r,t,ratio)
        _,_,x,y=v.transform(r,t)
        width=max(map(len,r["text"].split("\n")))*h/ratio
        if h<.025: flag(r,"small_text",text=r["text"],height=round(h,4))
        if abs(y)+h*r["text"].count("\n")+h>.95 or abs(x)+width>1:
            flag(r,"text_edge",text=r["text"])
        if r["kind"]!="text": continue
        a=norm(r["text"])
        for q in texts:
            if q==r or q["kind"]!="subtitle": continue
            b=norm(q["text"])
            overlap=min(q["b"],r["b"])-max(q["a"],r["a"])
            if len(a)>=4 and a in b and len(a)>=len(b)*.65 and overlap>=.9*(r["b"]-r["a"]):
                flag(r,"duplicate_title",text=r["text"],subtitle=q["text"])
                break
    boards=[]
    for r in active:
        if any(m.get("type")=="transition" for m in r["refs"]): notes.add("转场按硬切近似")
        if r["kind"]!="video": continue
        m=r["m"]
        if not m.get("path"): notes.add("缺少视频路径"); continue
        a,b=max(start,r["a"]),min(start+duration,r["b"])
        t=(a+b)/2
        sx,sy,x,y=v.transform(r,t)
        aspect=m.get("width",0)/max(1,m.get("height",0))
        if not aspect or not sx or not sy: continue
        zx,zy=sx*min(1,aspect/ratio),sy*min(1,ratio/aspect)
        if any(m.get("type")=="canvas_blur" for m in r["refs"]) and zy<.8:
            for q in texts:
                if q["a"]<=t<q["b"] and q["kind"]=="text":
                    bottom=-v.transform(q,t)[3]
                    if abs(bottom-(zy-y))<v.text_height(q,t,ratio)+.10:
                        flag(q,"title_boundary",text=q["text"],edge=round(zy-y,3))
        if zx<=1.01 and zy<=1.01 and abs(x)+zx<=1.01: continue
        if len(boards)>=24:
            notes.add("原画对照达到24镜头上限，分窗继续")
            break
        rd=v.Reader(v.path_of(m["path"],root),v.source_time(r,t))
        try: raw=rd.at(v.source_time(r,t))
        finally: rd.close()
        im=Image.fromarray(raw[:,:,:3])
        w,h=im.size
        left,right=.5-(1+x)/2/zx,.5+(1-x)/2/zx
        top,bottom=.5-(1-y)/2/zy,.5+(1+y)/2/zy
        if right-left<.55: flag(r,"tight_crop",visible_x=[round(left,3),round(right,3)])
        key=(m["path"],round(v.source_time(r,t),5))
        if ocr and key not in cache:
            cache[key]=ocr(np.ascontiguousarray(raw[:,:,2::-1]))[0] or []
        draw=ImageDraw.Draw(im)
        for box,txt,score in cache.get(key,[]):
            if score<.72 or len(norm(txt))<4: continue
            l,u=np.min(box,axis=0)/[w,h]
            rr,dd=np.max(box,axis=0)/[w,h]
            if u<.55 or rr-l<.12: continue
            clipped=l<left-.003 or rr>right+.003 or u<top or dd>bottom
            draw.rectangle((l*w,u*h,rr*w,dd*h),outline="red" if clipped else "yellow",width=3)
            if clipped:
                flag(r,"caption_crop",ocr=txt,bounds=[round(float(l),4),round(float(rr),4)],confidence=round(float(score),3))
        draw.rectangle((left*w,top*h,right*w,bottom*h),outline="#00ffad",width=5)
        im.thumbnail((480,300))
        cell=Image.new("RGB",(480,300))
        cell.paste(im,((480-im.width)//2,(300-im.height)//2))
        boards.append((f"{t:.2f}s  "+r["s"]["id"][:8],cell))
    v.montage(boards,out/"source.jpg",2)
    return rows,findings

def propose(doc,rows,findings,fix,ratio,protected):
    new=copy.deepcopy(doc)
    edits=[]
    byid={s["id"]:s for s in draft.segments(new)}
    for r in rows:
        sid=r["s"]["id"]
        if not r["top"] or sid in protected: continue
        s=byid[sid]
        c=s.get("clip")
        if not c or s.get("common_keyframes") or s.get("keyframe_refs") or c.get("rotation"): continue
        issues=[f for f in findings if f["id"]==sid]
        codes={f["code"] for f in issues}
        if not codes: continue
        if "title_boundary" in codes and "captions" in fix and r["kind"]=="text":
            edge=max(f["edge"] for f in issues if f["code"]=="title_boundary")
            target=(edge+1)/2
            if abs(c["transform"]["x"])<.05 and target+v.text_height(r,r["a"],ratio)<.94:
                c["transform"]["y"]=-target
                edits.append(["clear_boundary",sid,round(-target,3)])
        if "duplicate_title" in codes and "duplicates" in fix and r["kind"]=="text":
            # Drop only the redundant instance in the copy. Preserve shared materials.
            tr=new["tracks"][r["ti"]]
            tr["segments"].remove(s)
            edits.append(["remove_duplicate",sid])
            continue
        if "small_text" in codes and "titles" in fix and r["kind"] in ("text","subtitle"):
            h=v.text_height(r,r["a"],ratio)
            if h<=0 or "\n" in r["text"]: continue
            x,y=c["transform"]["x"],c["transform"]["y"]
            goal=min(.052, (.88-abs(x))*ratio/max(1,len(r["text"])))
            if goal<=h or abs(y)+goal>.94: continue
            for k in "xy": c["scale"][k]*=goal/h
            edits.append(["scale_text",sid,round(goal/h,3)])
        if "caption_crop" in codes and "captions" in fix and r["ti"]==0 and r["kind"]=="video":
            m=r["m"]
            if ratio>=1 or m.get("width",0)<=m.get("height",0) or any(c.get("flip",{}).values()): continue
            if any(vv!=float(k.startswith("lower") if k.endswith("y") else "right" in k)
                   for k,vv in (m.get("crop") or {}).items()): continue
            if any(x.get("type","").startswith("canvas") for x in r["refs"]): continue
            if c["scale"]["x"]!=c["scale"]["y"] or c["transform"]["y"]!=0: continue
            bounds=[f["bounds"] for f in issues if f["code"]=="caption_crop"]
            # Keep the original focal point, include detected lower thirds and allow for OCR under-reading.
            focus=.5-c["transform"]["x"]/(2*c["scale"]["x"])
            l=max(0,min(min(p[0] for p in bounds)-.06,focus-.13))
            u=min(1,max(max(p[1] for p in bounds)+.06,focus+.13))
            z=max(1,min(c["scale"]["x"],1/(u-l)))
            center=min(1-.5/z,max(.5/z,(l+u)/2))
            c.update(scale={"x":z,"y":z},transform={"x":(1-2*center)*z,"y":0})
            uid=uuid.uuid4().hex
            new["materials"].setdefault("canvases",[]).append(dict(id=uid,type="canvas_blur",blur=.375,color="#00000000",source_platform=0))
            s.setdefault("extra_material_refs",[]).append(uid)
            edits.append(["fit_caption_blur",sid,round(z,3)])
    draft.check(new)
    return new,edits

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("timeline",type=Path)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--baseline",type=Path,help="Protect every existing segment ID in this timeline")
    p.add_argument("--mode",choices=["quick","standard","fine"],default="standard")
    p.add_argument("--fix",nargs="+",choices=["titles","duplicates","captions"],default=[])
    p.add_argument("--start",type=float,default=0)
    p.add_argument("--duration",type=float,default=120)
    p.add_argument("--fps",type=int,default=12)
    p.add_argument("--model",type=Path)
    p.add_argument("--no-ocr",action="store_true")
    args=p.parse_args()
    doc=draft.read(args.timeline)
    draft.check(doc)
    start=args.start
    length=min(args.duration,doc["duration"]/1e6-start)
    if not (0<=start and 0<length<=120 and 1<=args.fps<=60): p.error("Use positive windows up to 120s and 1-60 fps")
    ratio=doc["canvas_config"]["width"]/doc["canvas_config"]["height"]
    if not ratio>0: p.error("Bad canvas")
    protected={s["id"] for s in draft.segments(draft.read(args.baseline))} if args.baseline else set()
    args.out.mkdir(parents=True,exist_ok=False)
    notes={"本地模拟，富文本、字效、遮罩、滤镜、裁切参数和非线性曲线需原生复核"}
    quick=args.mode=="quick"
    ocr=None
    if not args.no_ocr and not quick:
        try:
            from rapidocr_onnxruntime import RapidOCR
            ocr=RapidOCR(intra_op_num_threads=2,inter_op_num_threads=1)
        except (ImportError,OSError) as e: notes.add("OCR 不可用 "+str(e))
    if not ocr: notes.add("未执行 OCR")
    cache={}
    report=dict(mode=args.mode,start=start,duration=length,total=doc["duration"]/1e6,ocr=bool(ocr),fps=args.fps)
    for label in ("before","after"):
        out=args.out/label
        out.mkdir()
        errors=[]
        structure(doc,errors)
        rows,issues=scan(doc,args.root,out,start,length,ratio,ocr,cache,notes)
        stats=report[label]=dict(structure=errors,findings=issues)
        if not quick:
            import review_audio
            stats["audio"]=review_audio.mix(doc,args.root,out,start,length,args.model)
        stats["video"]=v.render(rows,args.root,out,ratio,start,length,args.fps,notes,quick)
        print(label,[f["code"] for f in issues],errors,flush=True)
        if label=="before":
            if errors or not args.fix: break
            doc,edits=propose(doc,rows,issues,args.fix,ratio,protected)
            report["edits"]=edits
            if not edits: break
            # Re-evaluate title placement against the new foreground before encoding.
            if "captions" in args.fix:
                layout=args.out/"layout"
                layout.mkdir()
                probe,flags=scan(doc,args.root,layout,start,length,ratio,ocr,cache,notes)
                collisions=[f for f in flags if f["code"]=="title_boundary"]
                if collisions:
                    report["layout_warnings"]=collisions
                    doc,layout_edits=propose(doc,probe,collisions,["captions"],ratio,protected)
                    edits.extend(layout_edits)
        else:
            def keys(stage): return {(i["id"],i["code"]) for i in report[stage]["findings"]}
            report["new_warnings"]=sorted(keys("after")-keys("before"))
            report["resolved"]=sorted(keys("before")-keys("after"))
            if not errors: draft.write(args.out/"candidate.json",doc)
    report["notes"]=sorted(notes)
    (args.out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(args.out/"report.json")

if __name__=="__main__": main()
