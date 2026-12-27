"""Local approximate timeline renderer. Positions and times use Jianying conventions."""
from pathlib import Path
import json, os, re, subprocess, math
import av
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
import draft

def path_of(s, root):
    p = Path(re.sub(r"^##_draftpath_placeholder_[^/]+_##/", "", s.replace("\\","/")))
    if "://" in s or str(p).startswith(("//","\\\\")) or ".." in p.parts:
        raise ValueError("Use verified local files only")
    return root/p

def flatten(doc, notes):
    rows = []
    def walk(d, base, rate, lo, hi, order, inherited, chain, parents):
        mats = dict(inherited)
        mats.update({m["id"]:m for g in d["materials"].values() if isinstance(g,list)
                     for m in g if isinstance(m,dict) and m.get("id")})
        for ti,t in enumerate(d["tracks"]):
            if t.get("attribute",0) & 2:
                continue
            for s in t["segments"]:
                if not s.get("visible",True):
                    continue
                tr = s["target_timerange"]
                offset = base + tr["start"]/1e6/rate
                a,b = max(lo,offset), min(hi,offset+tr["duration"]/1e6/rate)
                if b<=a: continue
                src = (s.get("source_timerange") or {}).get("start",0)/1e6
                speed = rate * (s.get("speed") or 1)
                m = mats[s["material_id"]]
                refs = [mats[k] for k in s.get("extra_material_refs",[])]
                if any(k.get("property_type","").startswith("KFTypeCommonMask") for k in s.get("common_keyframes",[])):
                    notes.add("未模拟原生动态蒙版，需在剪映核对")
                idx = order + (s.get("render_index",ti),)
                child = next((r["draft"] for r in [m,*refs] if "draft" in r), None)
                if child:
                    if id(child) in chain or len(chain)>16 or speed<=0: raise ValueError("Unsupported nesting")
                    notes.add("复合片段仅近似叠加缩放与位移，外层裁边、旋转、混合和不同子画布未模拟")
                    parent = dict(s=s, src=src, offset=offset, speed=speed)
                    walk(child,offset-src/speed,speed,a,b,idx,mats,chain+[id(child)],(parent, *parents))
                    continue
                typ=m.get("type","")
                if typ not in ("video","photo","text","subtitle"):
                    if t["type"]!="audio": notes.add("未绘制 "+typ)
                    continue
                if s.get("reverse") or speed<=0:
                    notes.add("跳过倒放 "+s["id"])
                    continue
                row=dict(s=s,m=m,a=a,b=b,src=src,speed=speed,offset=offset,order=idx,
                         refs=refs,parents=parents,top=not order,ti=ti,kind=typ)
                if typ in ("text","subtitle"):
                    try:
                        rich=json.loads(m["content"])
                        row.update(text=rich["text"],style=rich["styles"][0])
                        if len(rich["styles"]) > 1:
                            notes.add("多样式字幕仅模拟首段样式，需在剪映核对高亮")
                    except (ValueError,KeyError,IndexError,TypeError):
                        notes.add("无法解析文字 "+s["id"])
                        continue
                rows.append(row)
    walk(doc,0,1,0,doc["duration"]/1e6,(),{},[id(doc)],())
    return sorted(rows,key=lambda r:r["order"])

def source_time(r,t):
    return max(0,r["src"]+(t-r["offset"])*r["speed"])

def transform(r,t):
    c=r["s"].get("clip") or {}
    sx,sy=[c.get("scale",{}).get(k,1) for k in "xy"]
    x,y=[c.get("transform",{}).get(k,0) for k in "xy"]
    for curve in r["s"].get("common_keyframes",[]):
        pts=curve["keyframe_list"]
        if not pts: continue
        val=float(np.interp(source_time(r,t)*1e6,[p["time_offset"] for p in pts],
                            [p["values"][0] for p in pts]))
        k=curve.get("property_type")
        if k=="KFTypeScaleX":
            sx=val
            if r["s"].get("uniform_scale",{}).get("on",True): sy=val
        elif k=="KFTypeScaleY": sy=val
        elif k=="KFTypePositionX": x=val
        elif k=="KFTypePositionY": y=val
    for parent in r.get("parents", ()):
        px,py,dx,dy = transform(parent,t)
        sx,sy,x,y = sx*px,sy*py,x*px+dx,y*py+dy
    return sx,sy,x,y

class Reader:
    def __init__(self,path,t):
        if not path.is_file(): raise FileNotFoundError(path)
        self.container=av.open(str(path),options={"protocol_whitelist":"file"})
        st=self.container.streams.video[0]
        st.thread_type="AUTO"
        st.thread_count=3
        self.origin=float((st.start_time or 0)*st.time_base)
        if t>0.01: self.container.seek(int((t+self.origin)*1e6),backward=True)
        self.frames=self.container.decode(st)
        self.last=None
        self.time=-1

    def at(self,t):
        if self.time<t-.0005:
            for frame in self.frames:
                self.time=(frame.time or 0)-self.origin
                if self.time>=t-.0005 or self.last is None:
                    w=min(frame.width,1280)
                    self.last=frame.reformat(width=w,height=round(frame.height*w/frame.width),format="rgba").to_ndarray()
                if self.time>=t-.0005: break
        if self.last is None or t-self.time>.15: raise ValueError("No decoded frame at "+str(t))
        return self.last

    def close(self):
        self.container.close()

def font_path():
    for p in [os.getenv("REVIEW_FONT"), "C:/Windows/Fonts/msyhbd.ttc",
              "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf",
              "/System/Library/Fonts/PingFang.ttc",
              "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
              "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
              "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"]:
        if p and Path(p).is_file(): return p
    raise ValueError("Set REVIEW_FONT to a local CJK font")

def text_height(r,t,ratio):
    return r["style"].get("size",8)*transform(r,t)[1]*min(1,ratio)/180

def draw_text(bg,r,t):
    h,w=bg.shape[:2]
    _,_,x,y=transform(r,t)
    size=max(4,min(h,round(h*text_height(r,t,w/h))))
    img=Image.fromarray(bg)
    draw=ImageDraw.Draw(img)
    font=ImageFont.truetype(font_path(),size)
    color=r["style"].get("fill",{}).get("content",{}).get("solid",{}).get("color",[1,1,1])
    draw.multiline_text(((1+x)*w/2,(1-y)*h/2),r["text"],font=font,anchor="mm",align="center",
                        fill=tuple(round(v*255) for v in color[:3]),stroke_width=max(1,size//14),stroke_fill="black")
    return np.asarray(img)

def composite(bg,rgba,r,t):
    h,w=bg.shape[:2]
    ih,iw=rgba.shape[:2]
    sx,sy,x,y=transform(r,t)
    f=min(w/iw,h/ih)
    c=r["s"].get("clip") or {}
    def warp(zx,zy,x,y,angle=0):
        a=math.radians(angle)
        mat=np.array([[zx*math.cos(a),-zy*math.sin(a)],[zx*math.sin(a),zy*math.cos(a)]])
        origin=np.array([w*(1+x),h*(1-y)])/2-mat@np.array([iw,ih])/2
        return cv2.warpAffine(rgba,np.column_stack((mat,origin)),(w,h))
    if any(m.get("type")=="canvas_blur" for m in r["refs"]):
        z=max(w/iw,h/ih)
        bg=cv2.GaussianBlur(warp(z,z,0,0)[:,:,:3],(0,0),min(h,w)/28)
    flip=c.get("flip",{})
    layer=warp(f*sx*(-1 if flip.get("horizontal") else 1),f*sy*(-1 if flip.get("vertical") else 1),x,y,c.get("rotation",0))
    alpha=layer[:,:,3:].astype(np.float32)*(c.get("alpha",1)/255)
    return (bg*(1-alpha)+layer[:,:,:3]*alpha).astype(np.uint8)

def montage(items,dest,cols=4):
    if not items: return
    w,h=items[0][1].size
    cols=min(len(items),cols)
    out=Image.new("RGB",(cols*w,math.ceil(len(items)/cols)*(h+22)),"#16191e")
    draw=ImageDraw.Draw(out)
    for i,(label,img) in enumerate(items):
        x,y=i%cols*w,i//cols*(h+22)
        out.paste(img,(x,y))
        draw.text((x+5,y+h+2),label,fill="white")
    out.save(dest,quality=92)

def render(rows,root,out,ratio,start,length,fps,notes,quick=False):
    w,h=[max(2,2*round(320*v)) for v in (min(1,ratio),min(1,1/ratio))]
    count=max(1,math.ceil(length*fps-1e-6))
    sample=set(np.linspace(0,count-1,min(24,count),dtype=int))
    special=set()
    for r in rows:
        if r["b"]<=start or r["a"]>=start+length: continue
        for t in (r["a"]-.1,r["a"],r["a"]+.1,(r["a"]+r["b"])/2):
            if start<=t<start+length: special.add(min(count-1,round((t-start)*fps)))
        for layer in (r, *r.get("parents", ())):
            for k in layer["s"].get("common_keyframes",[]):
                for p in k["keyframe_list"]:
                    t=layer["offset"]+(p["time_offset"]/1e6-layer["src"])/layer["speed"]
                    if start<=t<start+length: special.add(min(count-1,round((t-start)*fps)))
    special=sorted(special)
    special={special[i] for i in np.linspace(0,len(special)-1,min(36,len(special)),dtype=int)}
    proc=None
    if not quick:
        cmd=["ffmpeg","-nostdin","-v","error","-f","rawvideo","-s",f"{w}x{h}","-pix_fmt","rgb24","-r",str(fps),"-i","-"]
        if (out/"mix.wav").exists(): cmd+=["-i",str(out/"mix.wav"),"-c:a","aac"]
        proc=subprocess.Popen(cmd+["-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p","-movflags","+faststart",str(out/"preview.mp4")],stdin=subprocess.PIPE)
    readers={}
    boards,details,black,changes=[],[],[],[]
    last=None
    try:
        for i in (sorted(sample|special) if quick else range(count)):
            t=start+i/fps
            frame=np.zeros((h,w,3),np.uint8)
            for j,r in enumerate(rows):
                if t>=r["b"] and j in readers: readers.pop(j).close()
                if not r["a"]<=t<r["b"]: continue
                if "text" in r:
                    frame=draw_text(frame,r,t)
                    continue
                if not r["m"].get("path"): continue
                path=path_of(r["m"]["path"],root)
                if r["kind"]=="photo":
                    if "photo" not in r:
                        with Image.open(path) as img: r["photo"]=np.array(img.convert("RGBA"))
                    raw=r["photo"]
                else:
                    st=source_time(r,t)
                    if j not in readers: readers[j]=Reader(path,st)
                    raw=readers[j].at(st)
                frame=composite(frame,raw,r,t)
            gray=cv2.resize(cv2.cvtColor(frame,cv2.COLOR_RGB2GRAY),(80,60))
            if np.percentile(gray,99)<12: black.append(round(t,3))
            if last is not None and cv2.absdiff(gray,last).mean()>42: changes.append(round(t,3))
            last=gray
            if proc: proc.stdin.write(frame.tobytes())
            if i in sample or i in special:
                cell=(f"{t:.2f}s",Image.fromarray(frame).resize((w//2,h//2)))
                if i in sample: boards.append(cell)
                if i in special: details.append(cell)
    finally:
        for rd in readers.values(): rd.close()
        if proc:
            try:
                proc.stdin.close()
            except OSError:
                pass
            if proc.wait(): raise RuntimeError("FFmpeg preview failed")
    montage(boards,out/"overview.jpg",6 if ratio<1 else 4)
    montage(details,out/"details.jpg",6 if ratio<1 else 4)
    return dict(black=black,abrupt_change=changes,frames=count if not quick else len(sample|special))
