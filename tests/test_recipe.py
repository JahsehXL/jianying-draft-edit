import json
from pathlib import Path
import tempfile
import unittest
import wave
from PIL import Image

import catalog
import draft
import jy


class RecipeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()
        self.src = self.work/"素材"
        self.src.mkdir()
        Image.new("RGB",(120,90),"blue").save(self.src/"背景.png")
        for name, rate in [("原.wav", 48000), ("改.wav",48000), ("错误.wav",44100)]:
            with wave.open(str(self.src/name),"wb") as w:
                w.setparams((1,2,rate,rate,"NONE","none"))
                w.writeframes(bytes(rate*2))
        self.spec = dict(width=640,height=480,clips=[dict(path="背景.png",duration=3,start=0)],
                         audio=[dict(path="原.wav",start=0,duration=1)],
                         captions=[dict(text="测试",start=0,duration=1),
                                   dict(text="高亮字幕",start=1,duration=1,highlight="高亮",intro="冲屏位移"),
                                   dict(text="原生花字",start=2,duration=1,flower="立体综艺花字")],
                         allow_uncached=True)
        self.doc = self.work/"recipe.json"

    def create(self):
        return jy.execute(dict(action="create",root=str(self.src),spec=self.spec,out=str(self.doc)))

    def test_catalogue(self):
        self.assertGreater(catalog.search("sticker",limit=1)["total"],70000)
        self.assertEqual(catalog.search("sticker",free=True)["total"],0)
        self.assertEqual(catalog.exact("flower","立体综艺花字")["vip"],False)
        self.assertEqual(catalog.search("flower",free=True,limit=1,offset=1)["items"][0],
                         catalog.search("flower",free=True,limit=2)["items"][1])
        with self.assertRaises(ValueError):
            catalog.exact("flower","红黄火焰综艺花字")

    def test_cached_and_full_window(self):
        record = catalog.exact("text_intro","冲屏位移")
        folder = self.src/"animation"/record["resource_id"]/"mock"
        folder.mkdir(parents=True)
        (folder/"config.json").write_text("{}")
        query = dict(action="cached",root=str(self.src),kind="text_intro",name="冲屏位移")
        self.assertEqual(jy.execute(query)["count"],0)
        (folder/"anim.prefab").write_text("test")
        self.assertEqual(jy.execute(query)["paths"],[str(folder.resolve())])

    def test_recipe_edit_and_restore(self):
        data = self.create()
        self.assertEqual(data["total"],5)
        preview = jy.execute(dict(action="describe",input=str(self.doc),start=1,end=2))
        self.assertEqual(len(preview["segments"]),2)
        self.assertEqual(preview["segments"][-1]["frames"],[30,60])
        materials = draft.read(self.doc)["materials"]
        self.assertTrue(any(m.get("animations") for m in materials["material_animations"]))
        self.assertTrue(any(m["type"]=="text_effect" for m in materials["filters"]))
        dst = self.work/"临时草稿"
        jy.execute(dict(action="build",input=str(self.doc),root=str(self.src),out=str(dst)))
        self.assertEqual(jy.execute(dict(action="locate",query="临时",root=str(self.work)))["paths"],[str(dst)])
        meta = dst/"draft_meta_info.json"
        main = dst/"draft_content.json"
        self.assertEqual(draft.read(meta)["draft_id"],draft.read(main)["id"])
        self.assertEqual(len(draft.read(meta)["draft_materials"][0]["value"]),2)
        before = {p:p.read_bytes() for p in dst.rglob("*") if p.is_file()}
        job = self.work/"作业"
        args = dict(root=str(dst),job=str(job))
        base = jy.execute(dict(action="prepare", **args))["base"]
        a = next(s for s in data["segments"] if s.get("media")=="原.wav")
        replace = dict(op="replace_media",id=a["id"],old="原.wav",path=str(self.src/"改.wav"))
        gain = dict(op="frame_gain",id=a["id"],old="改.wav",fps=30,old_frames=[0,30],gain=.35)
        with self.assertRaisesRegex(ValueError,"sample rate"):
            jy.execute(dict(action="edit",input=base,root=str(dst),dry_run=True,
                            operations=[dict(replace,path=str(self.src/"错误.wav"))]))
        edited = jy.execute(dict(action="edit",input=base,root=str(dst),out=str(job/"new.json"),
                                 operations=[replace,gain]))
        stage = jy.execute(dict(action="stage",input=edited["path"],sha256=edited["sha256"],**args))
        self.assertIn(a["id"],stage["diff"]["segments"]["changed"])
        self.assertEqual(stage["diff"]["missing_media_ids"],[])
        media = self.src/"改.wav"
        raw = media.read_bytes()
        media.write_bytes(raw+b"unexpected")
        with self.assertRaisesRegex(ValueError,"source changed"):
            jy.execute(dict(action="apply",token=stage["token"],**args))
        media.write_bytes(raw)
        jy.execute(dict(action="apply",token=stage["token"],**args))
        result = draft.read(main)
        self.assertEqual(result["materials"]["audios"][-1]["type"],"extract_music")
        self.assertEqual(result["tracks"][1]["segments"][0]["volume"],.35)
        self.assertTrue(draft.read(meta)["draft_materials"][0]["value"][-1]["file_Path"].endswith("改.wav"))
        jy.execute(dict(action="restore",token=stage["token"],**args))
        self.assertEqual({p:p.read_bytes() for p in dst.rglob("*") if p.is_file()},before)

    def test_all_style_phases(self):
        first = dict(self.spec["clips"][0],filter="_1980",effect="_1998",transition="叠化",duration=1)
        second = dict(self.spec["clips"][0],start=1,duration=2)
        self.spec["clips"] = [first,second]
        self.spec["captions"] = [dict(text="动态",start=0,duration=2,intro="冲屏位移",outro="右上弹出",loop="VHS")]
        self.create()
        data = draft.read(self.doc)
        mats = data["materials"]
        self.assertTrue(all(mats[key] for key in ("filters","transitions","video_effects")))
        self.assertEqual(len(mats["material_animations"][-1]["animations"]),3)
        target = self.work/"styled"
        jy.execute(dict(action="build",input=str(self.doc),root=str(self.src),out=str(target)))
        result = jy.execute(dict(action="inspect",root=str(target),start=1,end=2))
        self.assertEqual(result["total"],2)
        self.assertEqual(result["segments"][-1]["text"],"动态")

    def test_photo_library(self):
        data = self.create()
        root = self.work/"photo"
        jy.execute(dict(action="build",input=str(self.doc),root=str(self.src),out=str(root)))
        cfg = dict(root=str(root),job=str(self.work/"job"))
        original = jy.execute(dict(action="prepare",**cfg))["base"]
        updated = self.work/"updated.png"
        Image.new("RGB",(80,60),"orange").save(updated)
        ops = [dict(op="replace_media",id=data["segments"][0]["id"],old="背景.png",path=str(updated))]
        edit = jy.execute(dict(action="edit",root=str(root),input=original,out=str(self.work/"photo.json"),operations=ops))
        stage = jy.execute(dict(action="stage",input=edit["path"],**cfg))
        jy.execute(dict(action="apply",token=stage["token"],**cfg))
        self.assertEqual(draft.read(root/"draft_meta_info.json")["draft_materials"][0]["value"][-1]["width"],80)
        jy.execute(dict(action="restore",token=stage["token"],**cfg))

    def test_plan_compatibility(self):
        self.spec["captions"] = self.spec["captions"][:1]
        data = self.create()
        sid = data["segments"][-1]["id"]
        aid = data["segments"][1]["id"]
        plan = dict(fps=30,edits=[
            dict(op="subtitle",segment=sid,old="测试",text="改字",frames=[3,27]),
            dict(op="insert_subtitle",segment=sid,old="改字",text="新增",frames=[30,60]),
            dict(op="replace",segment=aid,old="原.wav",path=str(self.src/"改.wav"),source_us=[0,1000000]),
            dict(op="volume",segment=aid,old="改.wav",gain=.5)])
        request = dict(action="edit_plan",input=str(self.doc),plan=plan,dry_run=True)
        result = jy.execute(request)
        self.assertEqual(result["segments"][1]["volume"],.5)
        self.assertEqual(result["segments"][2]["frames"],[3,27])
        self.assertEqual(result["segments"][3]["text"],"新增")
        plan["edits"][3]["old"]="原.wav"
        with self.assertRaisesRegex(ValueError,"old"):
            jy.execute(request)

    def test_recipe_guards(self):
        self.spec["allow_uncached"]=False
        with self.assertRaises(ValueError):
            self.create()
        self.spec["allow_uncached"]=True
        self.spec["captions"][1]["start"]=.5
        with self.assertRaisesRegex(ValueError,"Overlapping"):
            self.create()
        self.assertFalse(self.doc.exists())

    def test_mask_pixel_conversion(self):
        tmp = self.src/"mask.json"
        draft.write(tmp,dict(type="mask",resource_id="local",resource_type="rectangle",
                             path=str(self.src), config={}))
        self.spec.update(mask_template=str(tmp),captions=[])
        self.spec["clips"][0]["mask"]=dict(type="矩形",size=.5,rect_width=.8,
                                           keys=[dict(t=0,center_x=-12,width=60),dict(t=2,center_x=12,width=72)])
        self.create()
        mask = draft.read(self.doc)["materials"]["common_mask"][0]
        self.assertEqual(mask["config"]["centerX"],-.2)
        self.assertEqual(mask["config"]["width"],.5)
