# Jianying Draft Edit

[简体中文](../README.md) · [Download Skill](https://github.com/JahsehXL/jianying-draft-edit/releases/latest) · [SKILL.md](../SKILL.md) · [JSON Reference](../references/api.md) · [AGPL-3.0-only](../LICENSE)

[Multi-track plans](../references/plans.md), [frame edits](../references/precision.md), [style resources](../references/styling.md) and [media synchronization](../references/media-sync.md) are available in v0.5. The offline metadata index includes [third-party notices](../assets/catalog/README.md).

A model-agnostic **Agent Skill** for editing Jianying desktop projects locally. Your AI assistant (Codex, Antigravity, Cursor, or any assistant that supports Agent Skills and local Python execution) interprets your natural-language brief, inspects the timeline and media, edits a working copy, renders approximate previews, and builds an independent Jianying draft folder while keeping the original project untouched by default. Explicit in-place edits of closed plain JSON projects use [backup, staging, checked apply and restore](../references/transaction.md). See also [subtitle operations](../references/subtitle-ops.md) and [native operations](../references/native-ops.md).

## Setup

1. Download `jianying-draft-edit.zip` from the [latest release](https://github.com/JahsehXL/jianying-draft-edit/releases/latest) and extract it into your assistant's skills directory (for example `.agents/skills/jianying-draft-edit` or `.codex/skills/jianying-draft-edit`).
2. Install Python 3.10+ and put `ffmpeg` and `ffprobe` on `PATH`.
3. Install Python dependencies (example in PowerShell):

```powershell
python -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements.txt
& $py scripts/jy.py doctor
```

Keep your media and Jianying drafts in a separate working directory outside the skill folder. Ask your assistant to read `SKILL.md` if it does not auto-discover skills.

## Capabilities & Boundaries

- **Structured operations** ([references/api.md](../references/api.md)): assemble timelines (`add_video`, `add_audio`, `add_image`), add/replace plain text, transform, adjust gain, trim, move, remove, and add simple zooms, with `dry_run` preview and `sha256` snapshot verification.
- **Custom Python editing** ([references/editing.md](../references/editing.md)): for filters, masks, word-timed subtitles, batch production, or other `pyJianYingDraft` features beyond the built-in operations, the assistant writes project-specific Python and reuses local review and independent draft builds.
- **Background review & camera helpers** ([references/review.md](../references/review.md), [references/camera.md](../references/camera.md), [references/hyperframes.md](../references/hyperframes.md)): approximate video/audio preview, OCR lower-third checks, optional fixes, isolated dialogue accent analysis, manually seeded feature tracking, and transparent video overlays.
- **Limitations**: no decryption, no live editor sync, no automatic speaker identification, and no guarantee of exact parity with Jianying-exclusive effects. Review output is an approximation; verify sensitive edits directly in Jianying.

Tested locally on Windows with Python 3.12 and `pyJianYingDraft` 0.3.1, with automated CI on Ubuntu and Windows. Earlier samples were spot-checked in Jianying Pro 12.0.0.15020.

Use only trusted local projects and permitted media. Do not share private timelines, paths, credentials, or frames publicly.

## License

Copyright © 2026 JahsehXL. Original code and documentation starting with v0.3.0 are licensed under [AGPL-3.0-only](../LICENSE). The earlier v0.2.0 release retains its historical MIT license. Third-party dependencies, models, fonts, and media remain under their own licenses.
