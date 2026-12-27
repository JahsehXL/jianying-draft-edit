"""Rebuild the offline, metadata-only catalogue from pinned upstream files."""
import ast
import gzip
import hashlib
import json
from pathlib import Path
import sys

PINS = {"LICENSE":"f49a4e16e68b128803cc2dcea614603632b04eac",
        "NOTICE":"444b4050230ea1c852fb72451aef6c30fa1e8e01",
        "bubble.json":"3795458fa9c6b0a9d63400b5f61713aa57576632",
        "glow.json":"cf90d7010613d8bab333930bad577a1467a55a73",
        "sticker.json":"786af92375fbeaa68d981555ee058595431ee501",
        "text_template.json":"f76a3aefe462ec9a3e83b377818d1038c74d2402",
        "text_effect_map_generated.py":"a06c3a952b5711a11a5c5bd5f89e41d4b8e4aa0f"}


def build(src, out):
    data, index = {}, {}
    for name, oid in PINS.items():
        raw = (src/name).read_bytes()
        if hashlib.sha1(b"blob %d\0" % len(raw) + raw).hexdigest() != oid:
            raise ValueError("Unexpected upstream data " + name)
        data[name] = raw
    for kind in ("bubble", "glow", "sticker", "text_template", "flower"):
        if kind == "flower":
            rows = ast.literal_eval(ast.parse(data["text_effect_map_generated.py"]).body[0].value).values()
        else:
            rows = json.loads(data[kind+".json"])
        index[kind] = [[r.get("title") or r["name"], str(r.get("sticker_id") or r.get("resource_id") or r["id"]),
                        str(r.get("effect_id") or ""), r.get("is_vip")] for r in rows]
    out.mkdir(parents=True, exist_ok=True)
    for name in ("LICENSE","NOTICE"):
        (out/name).write_bytes(data[name])
    payload = json.dumps(index, ensure_ascii=False, separators=(",",":")).encode()
    (out/"resources.gz").write_bytes(gzip.compress(payload, mtime=0))
    print(hashlib.sha256(payload).hexdigest(), {k:len(v) for k,v in index.items()})


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(__file__).resolve().parents[1]/"assets"/"catalog")
