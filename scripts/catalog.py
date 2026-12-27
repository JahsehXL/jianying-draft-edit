"""Offline metadata only. No remote asset loading or executable catalogue imports."""
from functools import lru_cache
import gzip
import hashlib
import json
from pathlib import Path

DIGEST = "2f40fac995d911f7d94c94334629b422f475255090c1377f8f29a7f7a8853564"
EXTRA = ("flower", "bubble", "sticker", "glow", "text_template")
ENUMS = {"filter":"FilterType", "transition":"TransitionType", "font":"FontType",
         "intro":"IntroType", "outro":"OutroType", "mask":"MaskType",
         "text_intro":"TextIntro", "text_outro":"TextOutro", "loop":"TextLoopAnim",
         "effect":"VideoSceneEffectType", "character":"VideoCharacterEffectType",
         "group":"GroupAnimationType", "audio_effect":"AudioSceneEffectType"}


@lru_cache(maxsize=1)
def _extra():
    path = Path(__file__).resolve().parents[1]/"assets"/"catalog"/"resources.gz"
    with gzip.open(path, "rb") as stream:
        raw = stream.read(8_000_000)
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("Resource index is damaged. Restore assets/catalog from this release.")
    return json.loads(raw)


def items(kind):
    if kind in EXTRA:
        for title, rid, eid, vip in _extra()[kind]:
            yield dict(key=title, name=title, resource_id=rid, effect_id=eid, vip=vip)
    elif kind in ENUMS:
        import pyJianYingDraft as jy
        for key, member in getattr(jy, ENUMS[kind]).__members__.items():
            m = member.value
            yield dict(key=key, name=getattr(m, "name", getattr(m, "title", key)),
                       resource_id=str(getattr(m,"resource_id","")), effect_id=str(getattr(m,"effect_id","")),
                       vip=getattr(m, "is_vip", None))
    else:
        raise ValueError(f"Unknown resource kind. Choose from {list(ENUMS)+list(EXTRA)}")


def exact(kind, name):
    rows = [r for r in items(kind) if r["key"] == name]
    if len(rows) != 1 or rows[0]["vip"] is not False:
        raise ValueError(f"Expected one explicitly free {kind} with exact key {name!r}")
    return rows[0]


def search(kind, query="", limit=50, free=False, offset=0):
    if (not isinstance(query,str) or type(free) is not bool or type(limit) is not int
            or not 1 <= limit <= 500 or type(offset) is not int or offset < 0):
        raise ValueError("Expected query string, boolean free, offset >= 0 and limit 1..500")
    rows, total = [], 0
    word = query.casefold()
    for r in items(kind):
        if free and r["vip"] is not False:
            continue
        if word and word not in " ".join(str(r[k]) for k in ("key","name","resource_id","effect_id")).casefold():
            continue
        if total >= offset and len(rows) < limit:
            rows.append(r)
        total += 1
    return dict(items=rows, total=total, offset=offset,
                source="capcut-mate c2557ca" if kind in EXTRA else "pyJianYingDraft",
                client_verified=False)


def cached(root, kind, name):
    """Return candidates only. Do not trigger a download or choose among versions."""
    record = exact(kind, name)
    root = Path(root)
    if not root.is_dir() or root.is_symlink() or str(root).replace(chr(92),"/").startswith("//"):
        raise ValueError("Select the local Jianying Cache folder")
    candidates = set()
    for key in ("resource_id","effect_id"):
        rid = record[key]
        if not rid.isdigit():
            continue
        for folder in root.glob("*/"+rid+"/*"):
            if (not folder.is_dir() or folder.is_symlink() or not folder.resolve().is_relative_to(root.resolve())
                    or not (folder/"config.json").is_file()):
                continue
            if kind in ("text_intro","text_outro","loop") and not (folder/"anim.prefab").is_file():
                continue
            candidates.add(str(folder.resolve()))
    return dict(resource=record, paths=sorted(candidates), count=len(candidates))
