"""Offline end-to-end installation check. Only touches a generated temporary project."""
import json
from pathlib import Path
import tempfile

import jy
import catalog


def check():
    index = {kind:len(rows) for kind,rows in catalog._extra().items()}
    if set(index) != set(catalog.EXTRA) or not all(index.values()):
        raise RuntimeError("Missing resource index")
    with tempfile.TemporaryDirectory(prefix="jy-check-") as folder:
        tmp = Path(folder)
        root, job = tmp/"临时项目", tmp/"工作"
        mirror = root/"Timelines"/"test"/"draft_content.json"
        mirror.parent.mkdir(parents=True)
        main = root/mirror.name
        mat = dict(id="text", type="text", content=json.dumps(dict(text="你好", styles=[dict(range=[0,2])])))
        seg = dict(id="title", material_id="text", target_timerange=dict(start=0, duration=1000000))
        doc = dict(id="test", fps=30, duration=2000000, tracks=[dict(type="text", segments=[seg])],
                   materials=dict(texts=[mat]))
        original = json.dumps(doc).encode()
        for file in (main, mirror):
            file.write_bytes(original)
        args = dict(root=str(root), job=str(job))
        base = jy.execute(dict(action="prepare", **args))["base"]
        op = dict(op="replace_text", id="title", old="你好", text="自检通过")
        edit = dict(action="edit", input=base, operations=[op])
        jy.execute(dict(edit, dry_run=True))
        out = jy.execute(dict(edit, out=str(job/"edited.json")))
        stage = jy.execute(dict(action="stage", input=out["path"], sha256=out["sha256"], **args))
        if main.read_bytes() != original or not stage["captions"]:
            raise RuntimeError("Preview or staging failed")
        args["token"] = stage["token"]
        jy.execute(dict(action="apply", **args))
        if main.read_bytes() != mirror.read_bytes() or jy.execute(
                dict(action="describe", input=str(main)))["segments"][0]["text"] != "自检通过":
            raise RuntimeError("Write check failed")
        jy.execute(dict(action="restore", **args))
        if any(file.read_bytes() != original for file in (main, mirror)):
            raise RuntimeError("Recovery check failed")
        return dict(version=jy.VERSION, index=index, temporary_draft=True, applied=True, restored=True)


if __name__ == "__main__":
    print(json.dumps(check()))
