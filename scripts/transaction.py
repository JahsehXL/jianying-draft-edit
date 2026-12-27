"""Transactional writes for plain-text native Jianying timelines.

A transaction owns a separate, complete backup and staged timeline. It checks the
entire draft for concurrent modifications and only changes the main timeline and
its active mirror. Closed projects are required because open editors cache state.
"""
import functools
import ctypes
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile

import draft

MAIN = 'draft_content.json'
META = 'transaction.json'


def _hash(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for data in iter(lambda: f.read(1024 * 1024), b''):
            h.update(data)
    return h.hexdigest()


def _linked(path):
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0) & 0x400)


def _paths(root, job):
    root, job = Path(root).absolute(), Path(job).absolute()
    for path in (root, job):
        for ancestor in (path, *path.parents):
            if ancestor.exists() and _linked(ancestor):
                raise ValueError('Linked path is not supported: ' + str(ancestor))
    root, job = root.resolve(), job.resolve()
    if not root.is_dir() or not (root / MAIN).is_file():
        raise ValueError('Select an existing draft directory')
    if root == job or root in job.parents or job in root.parents:
        raise ValueError('The job must be outside the draft directory')
    return root, job


def _snapshot(root):
    files = {}
    for base, dirs, names in os.walk(root, followlinks=False, onerror=lambda e: (_ for _ in ()).throw(e)):
        p = Path(base)
        for name in dirs + names:
            item = p / name
            if _linked(item):
                raise ValueError('Linked draft item: ' + str(item))
        for name in dirs:
            files[(p / name).relative_to(root).as_posix() + '/'] = 'directory'
        for name in names:
            item = p / name
            if not item.is_file():
                raise ValueError('Unsupported item: ' + str(item))
            files[item.relative_to(root).as_posix()] = _hash(item)
    return files


def _unlocked(root, names):
    if (root / '.locked').exists() or (root / '.lock').exists():
        raise ValueError('Draft has a lock file. Close the editor first')
    if os.name != 'nt':
        return
    # Open the files without sharing to detect readers and writers on Windows.
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
                       ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
    create.restype = ctypes.c_void_p
    close = kernel.CloseHandle
    close.argtypes = [ctypes.c_void_p]
    invalid = ctypes.c_void_p(-1).value
    for name in names:
        handle = create(str(root / name), 0x80000000, 0, None, 3, 0x80, None)
        if handle == invalid:
            raise ValueError('Draft file is in use: ' + name)
        close(handle)


def _token(info):
    payload = {k: info[k] for k in ("root", "before", "mirrors", "outputs", "changes")}
    if "sources" in info:
        payload["sources"] = info["sources"]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _exclusive(func):
    @functools.wraps(func)
    def run(root, job, *args, **kwargs):
        root, job = _paths(root, job)
        # Coordinate all jobs targeting this root, without adding files to the draft.
        lock = root.with_name("." + root.name + ".jy-transaction.lock")
        if os.name == "nt":
            # Delete-on-close releases the lock even if the process is killed.
            fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_TEMPORARY)
        else:
            import fcntl
            fd = os.open(root, os.O_RDONLY)
        try:
            if os.name != "nt":
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return func(root, job, *args, **kwargs)
        finally:
            os.close(fd)
    return run


def _read_manifest(job, root):
    info = json.loads((job / META).read_text(encoding='utf-8'))
    if info.get("state") != "prepared" and not info.get("outputs"):
        raise ValueError("Missing transaction outputs")
    if info.get('root') != str(root):
        raise ValueError('Transaction belongs to a different draft')
    if _linked(job / "backup") or _linked(job / META):
        raise ValueError("Linked transaction data")
    if _snapshot(job / "backup") != info["before"]:
        raise ValueError("Backup changed")
    if info["mirrors"] != _mirrors(job / "backup", draft.read(job / "backup" / MAIN)):
        raise ValueError("Unexpected mirror paths")
    if "outputs" in info:
        allowed = set(info["mirrors"]) | {"draft_meta_info.json", "draft_agency_info.json"}
        allowed.update((Path(name).parent / "common_attachment/attachment_id_mapping.json").as_posix()
                       for name in info["mirrors"])
        if not set(info["mirrors"]) <= info["outputs"].keys() <= allowed:
            raise ValueError("Unexpected output files")
        if info.get("token") != _token(info) or not info["outputs"].keys() <= info["before"].keys():
            raise ValueError("Transaction manifest changed")
        if info.get("after", {}) and info["after"] != {**info["before"], **info["outputs"]}:
            raise ValueError("Invalid transaction post-state")
    return info


def _write_manifest(job, info):
    path = job / META
    fd, tmp = tempfile.mkstemp(prefix='.manifest-', dir=job)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(info, f, ensure_ascii=False, sort_keys=True, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _mirrors(root, doc):
    """Identify active timeline using its ID. Other timelines stay untouched."""
    active = doc.get("id")
    if not isinstance(active, str) or Path(active).name != active or active in ("", ".", ".."):
        raise ValueError("Missing or invalid active timeline ID")
    layout = root / "timeline_layout.json"
    if layout.is_file() and draft.read(layout).get("activeTimeline") != active:
        raise ValueError("Active timeline ID differs from layout")
    folders = [root]
    if (root / "Timelines").exists():
        folders.append(root / "Timelines" / active)
    names = []
    digest = _hash(root / MAIN)
    for folder in folders:
        for name in (MAIN, "template-2.tmp"):
            file = folder / name
            if name != MAIN and not file.exists():
                continue
            if not file.is_file() or _hash(file) != digest:
                raise ValueError("Active timeline files differ or mirror is missing")
            names.append(file.relative_to(root).as_posix())
    return names


def prepare(root, job):
    root, job = _paths(root, job)
    if job.exists():
        raise ValueError('Use a new job directory')
    _unlocked(root, [MAIN])
    before = _snapshot(root)
    try:
        doc = draft.read(root / MAIN)
        draft.check(doc)
    except (UnicodeError, json.JSONDecodeError) as e:
        raise ValueError('Only readable JSON timelines are supported') from e
    if not isinstance(doc.get("id"), str) or not doc["id"].strip():
        raise ValueError("Missing timeline ID")
    mirrors = _mirrors(root, doc)
    _unlocked(root, mirrors)
    job.mkdir(parents=True)
    try:
        shutil.copytree(root, job / 'backup', copy_function=shutil.copy2)
        if _snapshot(job / 'backup') != before or _snapshot(root) != before:
            raise ValueError('Draft changed while backup was made')
        shutil.copy2(job / "backup" / MAIN, job / "base.json")
        info = dict(root=str(root), before=before, mirrors=mirrors, state='prepared')
        _write_manifest(job, info)
    except BaseException:
        shutil.rmtree(job)
        raise
    return dict(job=str(job), base=str(job / 'base.json'), files=len(before), mirrors=mirrors)


def _auxiliary(job, info, original, edited):
    """Stage only existing sidecars, preserving unrelated short IDs and metadata."""
    added = sorted({s["id"] for s in draft.segments(edited)} - {s["id"] for s in draft.segments(original)})
    import media_sync
    sidecars = media_sync.sidecars(job, info, original, edited)
    if added:
        paths = [(Path(name).parent / "common_attachment/attachment_id_mapping.json").as_posix()
                 for name in info["mirrors"]]
        maps = sorted({name for name in paths if name in info["before"]})
        if len({info["before"][name] for name in maps}) > 1:
            raise ValueError("Active ID mappings differ")
        for name in maps:
            data = draft.read(job / "backup" / name)
            mapping = data["id_mapping"]
            pairs = mapping["mapping"]
            ids = {p["uuid"] for p in pairs}
            shorts = {int(p["short_id"]) for p in pairs}
            start = int(mapping["next_index"])
            if (len(ids) != len(pairs) or len(shorts) != len(ids) or start <= max(shorts, default=-1)
                    or ids.intersection(added)):
                raise ValueError("Invalid ID mapping")
            pairs.extend(dict(uuid=sid, short_id=str(start+i)) for i,sid in enumerate(added))
            mapping["next_index"] = type(mapping["next_index"])(start+len(added))
            sidecars[name] = data
    meta = "draft_meta_info.json"
    if original["duration"] != edited["duration"] and meta in info["before"]:
        data = sidecars[meta] if meta in sidecars else draft.read(job / "backup" / meta)
        data["tm_duration"] = edited["duration"]
        sidecars[meta] = data
    return sidecars


def _source(job, info, name):
    if name in info["mirrors"]:
        return job / "staged.json"
    return job / ("sidecar-" + hashlib.sha256(name.encode()).hexdigest() + ".json")


def _diff_summary(original, edited, root):
    def index(doc):
        return {item["id"]:item for group in doc["materials"].values() if isinstance(group,list)
                for item in group if isinstance(item,dict) and item.get("id")}
    def compare(a,b):
        return dict(added=sorted(b.keys()-a.keys()), removed=sorted(a.keys()-b.keys()),
                    changed=sorted(k for k in a.keys() & b.keys() if a[k] != b[k]))
    missing = []
    for group in ("videos","audios"):
        for material in edited["materials"].get(group,[]):
            value = material.get("path")
            if not value:
                continue
            value = value.replace(chr(92),"/")
            if value.startswith("##_draftpath_placeholder_") and "_##/" in value:
                value = value.split("_##/",1)[1]
            if value.startswith("//") or "://" in value or ".." in Path(value).parts or not (root/value).is_file():
                missing.append(material["id"])
    return dict(segments=compare(*({s["id"]:s for s in draft.segments(doc)} for doc in (original, edited))),
                materials=compare(index(original),index(edited)), missing_media_ids=missing,
                settings=sorted(k for k in (original.keys() | edited.keys())-{"materials","tracks"}
                                if original.get(k)!=edited.get(k)))


def _caption_changes(original, edited):
    def rows(doc):
        texts = {m["id"]: m for m in doc["materials"].get("texts", [])}
        for seg in draft.segments(doc):
            if seg["material_id"] in texts:
                try:
                    text = json.loads(texts[seg["material_id"]]["content"])["text"]
                except (KeyError, ValueError, TypeError):
                    continue
                yield seg["id"], dict(text=text, **seg["target_timerange"])
    a, b = dict(rows(original)), dict(rows(edited))
    return [dict(id=k, old=a.get(k), new=b.get(k)) for k in sorted(a.keys() | b.keys())
            if a.get(k) != b.get(k)]


@_exclusive
def stage(root, job, input, *, sha256=None):
    root, job = _paths(root, job)
    info = _read_manifest(job, root)
    if info['state'] != 'prepared':
        raise ValueError('Transaction is not in prepared state')
    _unlocked(root, info['mirrors'])
    if _snapshot(root) != info['before'] or _snapshot(job / 'backup') != info['before']:
        raise ValueError('Draft or backup changed since preparation')
    raw = Path(input).read_bytes()
    if sha256 is not None and hashlib.sha256(raw).hexdigest() != sha256:
        raise ValueError("Edited input changed")
    original, edited = draft.read(job / "base.json"), json.loads(raw.decode("utf-8-sig"))
    if _hash(job / 'base.json') != info['before'][MAIN]:
        raise ValueError('Baseline changed')
    draft.check(edited)
    if original.get("id") != edited.get("id"):
        raise ValueError('Timeline ID changed')
    if draft.entries(original) != draft.entries(edited):
        raise ValueError('Nested draft changes require an independently built draft')
    changes = list(draft.changes(original, edited))
    if not changes:
        raise ValueError('No timeline changes')
    diff = _diff_summary(original, edited, root)
    extra = _auxiliary(job, info, original, edited)
    paths = {m.get("path") for group in ("videos","audios") for m in original["materials"].get(group,[])}
    sources = {}
    for group in ("videos","audios"):
        for m in edited["materials"].get(group,[]):
            value = m.get("path")
            if value and value not in paths:
                import media_sync
                path = media_sync._path(value,root)
                if job in path.parents:
                    raise ValueError("Replacement media must live outside the transaction folder")
                sources[str(path)] = _hash(path)
    info["sources"] = sources
    staged = job / "staged.json"
    draft.write(staged, edited)
    outputs = {name: _hash(staged) for name in info["mirrors"]}
    for name, data in extra.items():
        path = _source(job, info, name)
        draft.write(path, data)
        outputs[name] = _hash(path)
        changes.append("sidecar/" + name)
    info.update(state="staged", outputs=outputs, changes=changes)
    token = info["token"] = _token(info)
    _write_manifest(job, info)
    return dict(token=token, count=len(changes), changes=changes[:100], staged=str(staged),
                diff=diff, captions=_caption_changes(original, edited)[:100])


def _replace(path, source):
    fd, name = tempfile.mkstemp(prefix='.jy-write-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as out, source.open('rb') as src:
            shutil.copyfileobj(src, out)
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def _update(root, job, info, source_for, expected, result, next_info):
    if _snapshot(root) != expected or _snapshot(job / 'backup') != info['before']:
        raise ValueError('Draft or backup changed. Refusing to write')
    _unlocked(root, info['outputs'])
    # Keep immediate byte copies for recovery, including the possibility of unequal
    # original encoding across files on future formats.
    previous = {p: (root / p).read_bytes() for p in info['outputs']}
    done = []
    _write_manifest(job, dict(info, state="writing"))
    try:
        for p in info['outputs']:
            if _hash(root / p) != expected[p]:
                raise ValueError('Timeline changed while writing')
            _replace(root / p, source_for(p))
            done.append(p)
        actual = _snapshot(root)
        if actual != result:
            raise ValueError('Readback did not match expected draft')
        _write_manifest(job, next_info)
    except BaseException:
        for p in reversed(done):
            if _hash(root / p) != result[p]:
                # Never overwrite a third-party edit that arrived during rollback.
                continue
            fd, name = tempfile.mkstemp(prefix='.jy-rollback-', dir=(root / p).parent)
            try:
                with os.fdopen(fd, 'wb') as f:
                    f.write(previous[p]); f.flush(); os.fsync(f.fileno())
                os.replace(name, root / p)
            finally:
                if os.path.exists(name): os.unlink(name)
        if _snapshot(root) == expected:
            _write_manifest(job, info)
        raise


@_exclusive
def apply(root, job, token):
    root, job = _paths(root, job)
    info = _read_manifest(job, root)
    if not token or info['state'] != 'staged' or token != info.get('token'):
        raise ValueError('Wrong transaction state or token')
    for p, digest in info["outputs"].items():
        path = _source(job, info, p)
        if _linked(path) or _hash(path) != digest:
            raise ValueError("Staged timeline changed")
    for path, digest in info.get("sources", {}).items():
        if _hash(Path(path)) != digest:
            raise ValueError("Replacement source changed since stage")
    expected = info["before"]
    result = {**expected, **info["outputs"]}
    _update(root, job, info, lambda p: _source(job, info, p), expected, result,
            dict(info, state="applied", after=result))
    return dict(state='applied', files=list(info['outputs']), token=token)


@_exclusive
def restore(root, job, token):
    root, job = _paths(root, job)
    info = _read_manifest(job, root)
    if not token or info['state'] not in ('applied', 'writing') or token != info.get('token'):
        raise ValueError('Wrong transaction state or token')
    if info["state"] == "writing":
        # Interrupted apply or restore: only accept whole files matching one of
        # the two reviewed revisions, with no other files added or changed.
        expected = _snapshot(root)
        if expected.keys() != info["before"].keys() or any(
                h not in (info["before"][p], info["outputs"].get(p)) for p, h in expected.items()):
            raise ValueError("Unexpected changes during interrupted transaction")
    else:
        expected = info["after"]
    _update(root, job, info, lambda p: job / 'backup' / p, expected, info['before'],
            dict(info, state="restored"))
    return dict(state='restored', files=list(info['outputs']))
