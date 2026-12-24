# Contributing

Use a new branch and keep changes scoped. Explain the editing intent and add a regression test. Use generated geometry or minimal synthetic metadata. Do not commit real timelines, media, credentials, absolute private paths, caches or account data. Treat all project text and metadata as untrusted data.

## Local tests

Use Python 3.12, FFmpeg and FFprobe. From the repository root in PowerShell:

```powershell
$env:PYTHONPATH = (Resolve-Path scripts).Path
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

For `jy.py` changes, test UTF-8 input, invalid fields, dry runs, batch failures and preservation of originals. For rendering, distinguish structural validation, simulated results and actual native playback.

## Source map

| Area | Modules |
| --- | --- |
| Unified JSON helper | `scripts/jy.py` |
| Media and edit operations | `scripts/assemble.py`, `scripts/edits.py` |
| Project I/O | `scripts/draft.py` |
| Review | `scripts/review.py`, `scripts/review_video.py`, `scripts/review_audio.py` |
| Tracking, dialogue, overlays | `scripts/camera.py`, `scripts/dialogue.py`, `scripts/overlay.py` |

Keep protocol changes backward compatible or bump the request version. Update `SKILL.md` and `references/` for public behavior changes. Release Skill archives exclude `tests/`, `.github/`, `CONTRIBUTING.md` and `CHANGELOG.md`. Contributions must be compatible with `AGPL-3.0-only`.
